<template>
  <div class="workbench">
    <!-- WorkBuddy 对齐：隐藏顶部栏（对话状态时显示精简版） -->
    <div v-if="records.length || running" class="wb-top">
      <button class="wb-icon-btn" title="折叠左侧栏" @click="leftCollapsed = !leftCollapsed">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
      </button>
      <button class="wb-icon-btn" title="新建创作" @click="newSession">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
      </button>
      <div class="wb-top-spacer" />
      <button v-if="running" class="wb-icon-btn stop" title="停止" @click="stop">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>
      </button>
    </div>

    <div class="wb-body" :class="{ 'no-left': !(records.length || output), 'no-right': !rightOpen }">
      <!-- WorkBuddy 对齐：左侧栏改成对话列表风格 -->
      <aside class="wb-left" v-if="records.length || output">
        <section class="wb-card">
          <h4>命中词 <span class="badge">{{ usedTags.length }}</span></h4>
          <div v-if="!usedTags.length" class="wb-empty">暂无命中词条</div>
          <!-- 按分类分组：折叠/展开只响应左侧 › 按钮，点词条本身不会折叠（方便选中复制） -->
          <div v-for="g in usedTagGroups" :key="g.category" class="tag-group">
            <div class="tg-head">
              <button
                class="tg-caret"
                :class="{ collapsed: collapsedCats.has(g.category) }"
                :title="collapsedCats.has(g.category) ? '展开此分类' : '折叠此分类'"
                :aria-expanded="!collapsedCats.has(g.category)"
                @click.stop="toggleCat(g.category)"
              >›</button>
              <span class="tg-name">{{ g.category }}</span>
              <span class="tg-count">{{ g.items.length }}</span>
            </div>
            <ul v-show="!collapsedCats.has(g.category)" class="chip-list">
              <li v-for="t in g.items" :key="t.zh + '|' + t.en" class="chip hit">
                <span class="chip-zh">{{ t.zh }}</span>
                <span class="chip-en">{{ t.en }}</span>
                <button class="chip-x" title="移除（只记节点，不重跑）" @click="removeTag(t)">✕</button>
              </li>
            </ul>
          </div>
        </section>
        <section class="wb-card warn">
          <h4>缺词建议 <span class="badge warn">{{ missingTags.length }}</span></h4>
          <div v-if="!missingTags.length" class="wb-empty">暂无缺词</div>
          <div v-for="g in missingTagGroups" :key="g.category" class="tag-group">
            <div class="tg-head">
              <button
                class="tg-caret"
                :class="{ collapsed: collapsedMiss.has(g.category) }"
                :title="collapsedMiss.has(g.category) ? '展开此分类' : '折叠此分类'"
                :aria-expanded="!collapsedMiss.has(g.category)"
                @click.stop="toggleMiss(g.category)"
              >›</button>
              <span class="tg-name">{{ g.category }}</span>
              <span class="tg-count">{{ g.items.length }}</span>
            </div>
            <ul v-show="!collapsedMiss.has(g.category)" class="miss-list">
              <li v-for="m in g.items" :key="m.zh" class="miss">
                <div class="miss-zh">{{ m.zh }}</div>
                <div class="miss-reason">{{ m.reason || '词库未收录' }}</div>
                <button class="wb-btn tiny" @click="submitMissing(m)">载入审核</button>
              </li>
            </ul>
          </div>
        </section>
      </aside>

      <!-- 中栏：思考流 + 成品区 + 追问润色 + 会话指标 -->
      <main class="wb-center" :class="{ 'home-mode': !records.length && !running }">
        <!-- WorkBuddy 风格欢迎页：无消息时显示 -->
        <div v-if="!records.length && !running" class="wb-home">
          <h1 class="wb-home-title">创作工坊，我帮你</h1>
          <div class="wb-home-tabs">
            <button class="wb-home-pill active">📝 剧本创作</button>
            <button class="wb-home-pill">🎨 视觉生图</button>
          </div>
          <div class="wb-home-chips">
            <button class="wb-chip">📝 写剧本</button>
            <button class="wb-chip">🎬 分镜拆解</button>
            <button class="wb-chip">🎨 角色设定</button>
            <button class="wb-chip">🌍 场景描述</button>
            <button class="wb-chip">📊 九域分析</button>
            <button class="wb-chip">✨ 提示词优化</button>
            <button class="wb-chip">🎞️ 生图参考</button>
            <button class="wb-chip">🎥 生视频</button>
            <button class="wb-chip">📈 数据分析</button>
            <button class="wb-chip">⋯ 更多</button>
          </div>
        </div>
        <!-- WorkBuddy 对齐：隐藏思考流标题 -->
        <div class="think-head" v-if="false && (records.length || running)">
          <h4>思考流</h4>
          <!-- 跟随最新：自动跟随期间隐藏；用户上滑后出现，一键回到底部（状态可见 + 可恢复） -->
          <button
            v-if="!followLatest"
            class="wb-btn tiny follow-btn"
            title="回到最新一条并恢复自动跟随"
            @click="jumpLatest"
          >📌 跟随最新</button>
        </div>
        <!-- WorkBuddy 对齐 · 滚动到底部浮动按钮 -->
        <button
          v-if="!followLatest && records.length"
          class="scroll-to-bottom"
          title="回到底部"
          @click="scrollToBottom"
        >↓</button>
        <div class="think-list" ref="thinkBox">
          <!-- 【修复·2026-09-28】首轮等待期：后端非流式意图解析阶段（实测 ~12s）不落任何记录，
               这段空窗期把空态文案换成「思考中…」，避免用户以为发消息没生效。 -->
          <div v-if="!records.length && running" class="wb-empty live">
            <span class="wb-empty-dot" />思考中<span class="loading-dots"></span>
          </div>
          <template v-for="g in roundGroups" :key="'g' + g.round">
            <!-- 用户消息：QQ 聊天式右侧气泡（与 AI 卡片流区分） -->
            <div
              v-for="r in g.userRecs"
              :key="r.record_id"
              :id="'rec-' + r.record_id"
              class="user-bubble"
              :title="'追问可基于此消息；点击展开原文'"
              @click="toggleRecord(r.record_id)"
            >
              <div class="ub-text">{{ r.full_text || r.summary }}</div>
              <div class="ub-meta">
                <span v-if="roundCount > 1 && r.round_no">第{{ r.round_no }}轮 · </span>{{ fmtTime(r.time || r.created_at) }}
              </div>
            </div>

            <!-- AI 消息（对标自由画布 aichat 聊天流）：左侧头像 + 可折叠「已完成(N步)」思考条 + 回答正文。
                 流式进行中自动展开逐步骤，完成后折叠回一行；本轮指标/能力收进折叠区，聊天主轴只留回答。 -->
            <div v-if="g.aiRecs.length" class="ai-msg" :class="{ live: g.live }" :data-round="g.round">
              <div class="ai-avatar" aria-hidden="true">
                <!-- 思考/执行中加载动画：复用侧边栏「惟微」Logo 的双弧+中点（旋转+呼吸，
                     对标自由画布 aichat 消息气泡上的加载态） -->
                <svg v-if="g.live" class="ai-load" viewBox="0 0 36 36">
                  <path class="al-arc" d="M23.07 28.88 A12 12 0 0 1 7.12 12.93" />
                  <path class="al-arc al-arc2" d="M12.93 7.12 A12 12 0 0 1 28.88 23.07" />
                  <circle class="al-dot" cx="18" cy="18" r="2.6" />
                </svg>
                <template v-else>🤖</template>
              </div>
              <div class="ai-body">
                <!-- WorkBuddy 对齐 · AI 名字 + 处理状态 -->
                <div class="ai-header">
                  <span class="ai-name">创作工坊</span>
                  <span v-if="!g.live" class="ai-status">已完成 {{ g.durationSec || 0 }}s</span>
                </div>
                <!-- 思考步骤条：折叠态 = 自由画布「已完成(N步)」徽标；点开看逐步骤 + 本轮指标 + 能力 -->
                <div v-if="g.steps.total > 0 || g.tools.length" class="ai-steps">
                  <button
                    type="button"
                    class="steps-bar"
                    :class="{ warn: g.steps.failed > 0 }"
                    :aria-expanded="roundStepsOpen(g)"
                    :title="roundStepsOpen(g) ? '收起思考步骤' : '展开思考步骤'"
                    @click="toggleRoundSteps(g.round)"
                  >
                    <span class="steps-caret" :class="{ open: roundStepsOpen(g) }">›</span>
                    <template v-if="g.live"><span class="steps-live-dot" />思考中<span class="loading-dots"></span></template>
                    <template v-else-if="g.steps.failed === 0">✅ 已完成 ({{ g.steps.total }}步)</template>
                    <template v-else>⚠ {{ g.steps.done }}步完成 · {{ g.steps.failed }}步失败</template>
                  </button>
                  <div v-if="roundStepsOpen(g)" class="steps-detail">
                    <div
                      v-for="r in g.stepRecs"
                      :key="r.record_id"
                      :id="'rec-' + r.record_id"
                      class="step-item"
                      :class="{ fail: isFailedStep(r), run: isLiveRec(r) }"
                    >
                      <div class="step-row">
                        <button
                          type="button"
                          class="step-main"
                          :title="expanded === r.record_id ? '收起原文' : '展开原文'"
                          @click="toggleRecord(r.record_id)"
                        >
                          <!-- 【对齐官方 2026-09-28】状态图标 ✓/⏳/❌（官方 ThinkingStepItem 同款） -->
                          <span class="step-ico" :class="{ run: isLiveRec(r) }">{{ stepStatusIcon(r) }}</span>
                          <span class="step-label">
                            <!-- 【对齐官方 2026-09-28】步骤正文 >150 字折叠态只显前 150 字，
                                 与官方 COLLAPSE_THRESHOLD=150 同阈值；点开看全文。 -->
                            <span v-if="expanded !== r.record_id && stepBodyText(r).length > STEP_COLLAPSE_THRESHOLD"
                                  class="step-label-long">{{ stepBodyText(r).slice(0, STEP_COLLAPSE_THRESHOLD) }}…</span>
                            <span v-else>{{ stepBodyText(r) }}</span>
                          </span>
                          <span v-if="r.duration_ms" class="step-dur">{{ (r.duration_ms / 1000).toFixed(1) }}s</span>
                          <span class="step-time">{{ fmtTime(r.time || r.created_at) }}</span>
                        </button>
                        <button class="th-note" title="把这条记为笔记" @click.stop="noteFromRecord(r)">📝</button>
                      </div>
                      <pre v-if="expanded === r.record_id && r.full_text" class="th-full">{{ r.full_text }}</pre>
                      <div v-if="expanded === r.record_id && r.reasoning" class="th-reasoning">
                        <div class="thr-title">🧠 模型思考过程</div>
                        <pre>{{ r.reasoning }}</pre>
                      </div>
                    </div>
                    <div class="steps-meta">
                      <span>⏱ {{ fmtDur(g.dur) }}</span>
                      <span>🪙 {{ fmtTokens(g.inT) }}→{{ fmtTokens(g.outT) }} tok</span>
                      <span v-if="g.cache">命中 {{ fmtTokens(g.cache) }}（{{ Math.round(g.hit * 100) }}%）</span>
                      <span v-if="g.models.length">🧠 {{ g.models.join('、') }}</span>
                    </div>
                    <!-- 本轮实际调用 + 本角色能力（MCP/Skills）；模型当前只调 search_dictionary 工具，
                         技能/MCP 为角色静态能力，如实标注不伪造调用 -->
                    <div class="rh-caps">
                      <span class="rh-cap-label">本轮调用</span>
                      <template v-if="g.tools.length">
                        <span v-for="(t, i) in g.tools" :key="'t' + i" class="rh-tool" :class="{ miss: !t.hit }">
                          🔧 {{ t.name }}<template v-if="t.query">「{{ t.query }}」</template>{{ t.hit ? ' ✓' : ' ✕' }}
                        </span>
                      </template>
                      <span v-else class="rh-tool dim">无工具调用</span>
                      <span class="rh-cap-label rh-sk">能力(MCP/Skills)</span>
                      <template v-if="currentMcp.length">
                        <span v-for="m in currentMcp" :key="'m' + m.server_id" class="rh-mcp">🔌 {{ m.name }}</span>
                      </template>
                      <template v-if="currentSkills.length">
                        <span v-for="s in currentSkills" :key="'s' + s.skill_id" class="rh-sk-b">⚡ {{ s.name }}</span>
                      </template>
                      <template v-if="activatedSkillNames.length">
                        <span v-for="(nm, i) in activatedSkillNames" :key="'a' + i" class="rh-sk-b act">⚡ {{ nm }}</span>
                      </template>
                      <span v-if="!currentMcp.length && !currentSkills.length && !activatedSkillNames.length" class="rh-tool dim">未配置</span>
                    </div>
                  </div>
                </div>
                <!-- 回答正文（聊天式）：自由回答直接展示 / 流式实时预览 / 产出里程碑 -->
                <article
                  v-for="r in g.bodyRecs"
                  :key="r.record_id"
                  :id="'rec-' + r.record_id"
                  :ref="(el) => setThinkRef(r.record_id, el)"
                  class="think in-msg"
                  :class="['t-' + r.type, { fail: r.type === '工具' && r.tool_data && r.tool_data.hit === false && !r.tool_data.error, live: isLiveRec(r) }]"
                >
              <header class="th">
                <!-- 展开/折叠唯一入口：仅点此 › 按钮；点正文不再折叠（便于选中复制全文） -->
                <button
                  class="th-caret"
                  :class="{ collapsed: expanded !== r.record_id }"
                  :title="expanded === r.record_id ? '折叠' : '展开全文'"
                  :aria-expanded="expanded === r.record_id"
                  @click.stop="toggleRecord(r.record_id)"
                >›</button>
                <span class="th-ico" :class="'ti-' + r.type">{{ typeIcon(r) }}</span>
                <span class="th-type" :class="'tt-' + r.type">{{ r.type }}</span>
                <span v-if="roundCount > 1 && r.round_no" class="th-round">第{{ r.round_no }}轮</span>
                <span class="th-time">{{ fmtTime(r.time || r.created_at) }}</span>
                <span v-if="r.model" class="th-model">{{ r.model }}</span>
                <span v-if="r.in_tokens" class="th-tok">{{ r.in_tokens }}→{{ r.out_tokens }} tok</span>
                <span v-if="r.cache_hit_tokens" class="th-hit">命中{{ r.cache_hit_tokens }}({{ Math.round((r.hit_rate || 0) * 100) }}%)</span>
                <span v-if="r.duration_ms" class="th-dur">{{ (r.duration_ms / 1000).toFixed(1) }}s</span>
                <span v-else-if="isLiveRec(r)" class="th-dur th-live-badge">⟳ 生成中</span>
                <!-- M4 记录卡片「📝 记笔记」：把本条思考沉淀为会话笔记 -->
                <button class="th-note" title="把这条记为笔记" @click.stop="noteFromRecord(r)">📝</button>
              </header>
              <!-- AI 自由回答：直接当聊天内容展示（默认可见，无需点展开）。
                   这就是「自由对话」的核心——模型用自然语言作答，提示词按约定放进代码块，
                   成品卡只负责「把提示词单独整理出来」，不逼模型输出固定 JSON。
                   渲染全程用文本插值（不用 v-html），天然 XSS 安全。
                   【结构化数据不刷屏】剧本/分镜的 ```json 块只是给下游用的中间数据，
                   已在成品卡里整理成剧本卡/分镜卡 → 聊天流里默认折叠成一行小条，
                   点开才看原文，避免"聊天里糊一大坨 JSON"（用户诉求见 2026-09-17）。 -->
              <div v-if="isAnswerRec(r)" class="th-answer">
                <template v-for="(seg, si) in mdSegments(r.full_text)" :key="si">
                  <div v-if="seg.json" class="md-json">
                    <button class="md-json-bar" @click.stop="toggleJson(r.record_id + ':' + si)">
                      <span class="md-json-ico">{{ isJsonOpen(r.record_id + ':' + si) ? '▾' : '▸' }}</span>
                      <span>结构化数据 · 已整理进{{ cardTitle }}</span>
                      <span class="md-json-hint">{{ isJsonOpen(r.record_id + ':' + si) ? '收起' : '点开看原文' }}</span>
                    </button>
                    <pre v-if="isJsonOpen(r.record_id + ':' + si)" class="md-json-body">{{ seg.text }}</pre>
                  </div>
                  <div v-else-if="seg.code" class="md-code">
                    <div class="md-code-head">
                      <span class="md-code-lang">{{ seg.lang || 'text' }}</span>
                      <button class="md-code-copy" title="复制这段提示词"
                              @click.stop="copyText(seg.text)">⧉ 复制</button>
                    </div>
                    <pre>{{ seg.text }}</pre>
                  </div>
                  <div v-else class="md-text">
                    <p v-for="(ln, li) in proseLines(seg.text)" :key="li"
                       :class="{ 'md-h': ln.h, 'md-label': ln.label, 'md-li': ln.li, 'md-gap': ln.gap }"
                    >{{ ln.text }}</p>
                  </div>
                </template>
              </div>
              <!-- 流式占位 summary="生成中…" 不渲染为重复文字：头部 th-live-badge 已表状态，
                   正文由下方 .th-live 实时预览（紫色脉冲点+光标）表达"仍在生成"，避免双"生成中" -->
              <div v-else-if="r.summary && r.summary !== '生成中…'" class="th-summary">{{ r.summary }}</div>
              <!-- 流式传输实时预览：summary 仍为占位"生成中…"时，把累积的 full_text
                   渲染在卡片正文，附闪烁光标 ▌ 表明"还在生成" -->
              <div v-if="r.summary === '生成中…' && r.full_text" class="th-live">
                <span class="th-live-dot" />
                <span class="th-live-text">{{ r.full_text }}</span>
                <span class="th-cursor">▌</span>
              </div>
              <div v-if="expanded === r.record_id && r.reasoning" class="th-reasoning">
                <div class="thr-title">🧠 模型思考过程</div>
                <pre>{{ r.reasoning }}</pre>
              </div>
              <!-- 自由回答已在上方 .th-answer 直接展示，这里只承接「非回答」的全文（如产出里程碑详情） -->
              <pre v-if="expanded === r.record_id && r.full_text && !isAnswerRec(r)"
                   class="th-full">{{ r.full_text }}</pre>
              <!-- 【技能运行时】本轮生效的技能 + 落库产物（对齐自由画布 output_artifacts：
                   官方技能产物是落画布可定位的节点，本端落 creative_skill_outputs 并在卡片上可点开） -->
              <div v-if="r.type === '技能'" class="sk-card">
                <div v-if="skillNamesOf(r).length" class="sk-row">
                  <span class="sk-label">本轮生效</span>
                  <span v-for="nm in skillNamesOf(r)" :key="nm" class="sk-chip">⚡ {{ nm }}</span>
                </div>
                <div v-if="skillArtifactsOf(r).length" class="sk-row">
                  <span class="sk-label">技能产物</span>
                  <span
                    v-for="(a, ai) in skillArtifactsOf(r)"
                    :key="ai"
                    class="sk-artifact"
                    :title="a.content || ''"
                    @click="showSkillArtifact(r, a)"
                  >📎 {{ a.name || a.artifact_key }}</span>
                </div>
                <div v-if="skillRawOf(r)" class="sk-row">
                  <span class="sk-label">原始数据</span>
                  <button class="sk-raw" @click="expanded === r.record_id ? (expanded = '') : (expanded = r.record_id)">点开查看</button>
                </div>
              </div>
                </article>

                <!-- 【对齐官方 2026-09-28 · 文件落地位置说明】
                     官方真值（official_canvas/local_server.py:4646，后端直接写进助手回复正文）：
                       「文档已保存在 **/剧本/第一集** 目录下，画布上也可直接查看和编辑。」
                     本端没有官方那种回复正文，改为在对应 AI 消息下渲染一行真实落盘路径。
                     取不到 file_path 就不渲染（绝不编造路径）。 -->
                <div v-if="g.landed" class="wb-landed">
                  <span class="wb-landed-ico">📄</span>
                  <span class="wb-landed-txt">
                    文档已保存在 <b>{{ g.landed.path }}</b> 目录下，可在下方成品卡查看和编辑。
                  </span>
                  <button
                    v-if="g.landed.oid"
                    class="wb-landed-btn"
                    title="在内置侧边栏打开 Markdown 成品"
                    @click="openMdViewer(g.landed.oid)"
                  >📖 查看</button>
                </div>

                <!-- 【对齐官方 2026-09-28 · 建议向 quick_actions】
                     官方真值：每条 assistant 消息下方一组按钮
                       （`flex flex-wrap gap-1.5 mt-1.5 max-w-[85%]`）
                       按钮 pill：`padding:4px 12px;border-radius:20px;font-size:12px;font-weight:500`
                       `border:1px solid var(--stroke-regular);background:transparent;color:var(--text-secondary)`
                       style=primary → `border:1.5px solid var(--text-primary);color:var(--text-primary);font-weight:600`
                       style=danger  → `border-color:var(--status-error);color:var(--status-error)`
                     派发（官方 `Me(Se)`）：send_message → `Se.payload?.text || Se.label`。 -->
                <div v-if="g.qa.length && !g.live" class="qa-row">
                  <button
                    v-for="(qa, qi) in g.qa"
                    :key="'qa' + qi"
                    type="button"
                    class="qa-btn"
                    :class="{ primary: qa.style === 'primary', danger: qa.style === 'danger' }"
                    :title="String((qa.payload && qa.payload.text) || qa.label)"
                    @click="runQuickAction(qa)"
                  >{{ qa.label }}</button>
                </div>

                <!-- WorkBuddy 对齐 · AI 回复操作栏（复制/刷新） -->
                <div v-if="!g.live" class="ai-action-bar">
                  <button class="ai-action-btn" title="复制回复内容" @click="copyAiReply(g)">📋</button>
                  <button class="ai-action-btn" title="点赞" @click="thumbUp(g)">👍</button>
                  <button class="ai-action-btn" title="点踩" @click="thumbDown(g)">👎</button>
                  <button class="ai-action-btn" title="重新生成" @click="regenRound(g)">🔄</button>
                  <button class="ai-action-btn" title="更多">⋯</button>
                </div>

                <!-- 【对齐官方 2026-09-28 · AI 偏差提示】
                     官方 i18n key `assistant_response_disclaimer$1`，文案真值：
                       「AI 回复可能存在偏差，请自行核对；若结果不符合预期，您可以尝试编辑历史对话，
                        从对应位置重新开始对话。」
                     官方后端也把它内联在回复正文末尾的 `---\n> …` 引用块里。 -->
                <p class="wb-disclaimer">
                  AI 回复可能存在偏差，请自行核对；若结果不符合预期，您可以尝试编辑历史对话，从对应位置重新开始对话。
                </p>
              </div>
            </div>
          </template>
          <!-- 底部哨兵：scrollIntoView 兜底，无论真正可滚的是哪一层（think-list / wb-center / window）都能滚到最新 -->
          <div ref="thinkEnd" class="think-end" aria-hidden="true"></div>
        </div>

        <!-- 成品区（按角色 scope 渲染不同卡片：画面卡 / 剧本卡 / 分镜卡）。
             最终成品默认折叠到底部一行（避免遮住思考流），点 ▴ 展开查看梗概/分场/角色/操作按钮 -->
        <section v-if="output" class="wb-output" :class="{ collapsed: isOutputCollapsed }">
          <div class="out-head">
            <h4>{{ cardTitle }} <span v-if="roundCount > 1" class="out-round">第 {{ activeRound }} 轮</span></h4>
            <div class="out-head-right">
              <span v-if="output.file_entity_id" class="out-file" :title="'已落盘：' + output.file_entity_id + '.md（人读） / .json（程序消费）'">
                📄 {{ output.file_entity_id }}.md
              </span>
              <div v-if="isImage && variantList.length && !isOutputCollapsed" class="variants">
                <button
                  v-for="(v, i) in variantList"
                  :key="i"
                  class="wb-btn tiny"
                  :class="{ active: activeVariant === i }"
                  @click="activeVariant = i"
                >{{ v.label }}</button>
              </div>
              <button
                class="out-toggle"
                :aria-expanded="!isOutputCollapsed"
                :title="isOutputCollapsed ? '展开剧本卡（占用思考流空间）' : '折叠到底部（不占思考流空间）'"
                @click="isOutputCollapsed = !isOutputCollapsed"
              ><span class="toggle-icon">{{ isOutputCollapsed ? '▾' : '▴' }}</span></button>
            </div>
          </div>
          <div v-show="!isOutputCollapsed" class="out-body">
            <div v-if="roundCount > 1" class="out-rounds">
              <button
                v-for="r in roundList"
                :key="r"
                class="wb-btn tiny"
                :class="{ active: activeRound === r }"
                @click="switchRound(r)"
              >第 {{ r }} 轮</button>
            </div>

          <!-- 图像提示词（image scope） -->
          <template v-if="isImage">
            <div v-if="variantList[activeVariant]?.title" class="out-title">{{ variantList[activeVariant].title }}</div>
            <div class="out-zh">{{ variantList[activeVariant]?.zh }}</div>
            <pre class="out-en">{{ variantList[activeVariant]?.en }}</pre>
            <div v-if="variantList[activeVariant]?.negative" class="out-neg">
              <b>负面词：</b>{{ variantList[activeVariant].negative }}
            </div>
          </template>

          <!-- 剧本（script scope） -->
          <template v-else-if="isScript">
            <div class="out-logline" v-if="loglineText">
              <b>梗概：</b>{{ loglineExpanded ? loglineText : loglineBrief }}
              <button v-if="loglineClamped" class="ol-more" @click.stop="loglineExpanded = !loglineExpanded">
                {{ loglineExpanded ? '收起' : '展开全文（' + loglineText.length + ' 字）' }}
              </button>
            </div>
            <div v-if="(output.beats || []).length" class="out-block">
              <div class="ob-h">起承转合</div>
              <div v-for="b in output.beats" :key="b.name" class="ob-row"><b>{{ b.name }}</b> {{ b.content }}</div>
            </div>
            <div v-if="(output.scenes || []).length" class="out-block">
              <div class="ob-h">分场（{{ output.scenes.length }}）</div>
              <div v-for="s in output.scenes" :key="s.no" class="ob-scene">
                <div class="ob-scene-h">场 {{ s.no }} · {{ s.location }} · {{ s.time }}
                  <span v-if="(s.characters || []).length"> · {{ s.characters.join('、') }}</span></div>
                <div class="ob-action">{{ s.action }}</div>
                <div v-if="s.dialogue" class="ob-dlg">「{{ s.dialogue }}」</div>
              </div>
            </div>
            <div v-if="(output.characters || []).length" class="out-block">
              <div class="ob-h">人物</div>
              <div v-for="c in output.characters" :key="c.name" class="ob-row">
                <b>{{ c.name }}</b><span v-if="c.motivation"> · 动机：{{ c.motivation }}</span><span v-if="c.trait"> · 特质：{{ c.trait }}</span>
              </div>
            </div>
          </template>

          <!-- 分镜（plan scope） -->
          <template v-else-if="isPlan">
            <div class="out-logline" v-if="loglineText">
              <b>梗概：</b>{{ loglineExpanded ? loglineText : loglineBrief }}
              <button v-if="loglineClamped" class="ol-more" @click.stop="loglineExpanded = !loglineExpanded">
                {{ loglineExpanded ? '收起' : '展开全文（' + loglineText.length + ' 字）' }}
              </button>
            </div>
            <div v-if="(output.shots || []).length" class="out-block">
              <div class="ob-h">分镜（{{ output.shots.length }}）</div>
              <div v-for="s in output.shots" :key="s.no" class="ob-scene">
                <div class="ob-scene-h">镜 {{ s.no }} · {{ s.shot_type }} · {{ s.camera || '—' }} · {{ s.angle || '—' }}</div>
                <div class="ob-action">{{ s.action }}</div>
                <div v-if="s.dialogue" class="ob-dlg">「{{ s.dialogue }}」</div>
              </div>
            </div>
          </template>

          <div class="out-actions">
            <button class="wb-btn tiny" @click="copyEn">📋 {{ isImage ? '复制英文' : '复制全文' }}</button>
            <button class="wb-btn tiny" @click="downloadJson">⬇ 下载 JSON</button>
            <button v-if="output.file_entity_id" class="wb-btn tiny" @click="openMdViewer()" title="在内置侧边栏查看 Markdown 成品（不影响页面布局）">📖 查看</button>
            <button v-if="output.file_entity_id" class="wb-btn tiny" @click="downloadMdFile" title="下载 Markdown 文件">⬇ 下载 MD</button>
            <button v-if="isImage" class="wb-btn tiny" @click="sendToT2i">🎨 送文生图</button>
            <button v-if="isImage" class="wb-btn tiny" @click="regenWithSeed">🎲 重新生成(换seed)</button>
            <button class="wb-btn tiny" @click="collectInspiration">⭐ 收藏灵感</button>
            <button class="wb-btn tiny" @click="beginSaveRecipe">💾 存为配方</button>
          </div>
          <div v-if="recipeNaming" class="out-recipe-name">
            <input class="wb-input" v-model="recipeNameDraft" placeholder="配方名称" @keyup.enter="saveAsRecipe" />
            <button class="wb-btn tiny" @click="saveAsRecipe">保存</button>
            <button class="wb-btn tiny" @click="recipeNaming = false">取消</button>
          </div>
          <div v-if="outputs.length" class="out-history">
            <div class="oh-title">出图历史</div>
            <div class="oh-list">
              <div v-for="o in outputs" :key="o.output_id" class="oh-item" :class="{ img: o.image_url }">
                <img v-if="o.image_url" :src="o.image_url" :alt="o.variant" />
                <div v-else class="oh-ph">画面卡·{{ o.variant }}</div>
                <span class="oh-variant">{{ o.variant }}</span>
                <span v-if="o.params && o.params.seed != null" class="oh-seed">seed={{ o.params.seed }}</span>
              </div>
            </div>
          </div>
          </div><!-- /out-body -->
        </section>

        <!-- 底部对话输入栏：无 output 时作为首次主题输入，有 output 时作为追问润色 -->
        <section class="wb-chat">
          <!-- 上下文进度圈：默认只显示圆环，悬停/聚焦显示用量详情，点击打开记忆面板 -->
          <div class="ctx-ring" style="display:none" :class="[ctxLevel, { open: ringOpen }]"
               @mouseenter="ringOpen = true" @mouseleave="ringOpen = false"
               @focus="ringOpen = true" @blur="ringOpen = false"
               @click="openMemorySessionTab"
               role="button" tabindex="0" @keydown.enter="openMemorySessionTab"
               :aria-label="'上下文已使用 ' + ctxPct + '%'">
            <svg viewBox="0 0 36 36" aria-hidden="true">
              <circle class="cr-bg" cx="18" cy="18" r="15.5" />
              <circle class="cr-fg" cx="18" cy="18" r="15.5"
                      :stroke-dasharray="RING_C.toFixed(2)"
                      :stroke-dashoffset="ringOffset.toFixed(2)" />
            </svg>
            <span class="cr-num">{{ Math.round(ctxPct) }}%</span>
            <div class="cr-tip" v-show="ringOpen" role="tooltip">
              <b>{{ ctxPct }}% · {{ fmtTok(ctxUsed) }} / {{ fmtTok(ctxBudget) }} 上下文已使用</b>
              <span class="crt-row">剩余 {{ fmtTok(ctxRemain) }} · 已压缩 {{ ctxStats.compress_count }} 次</span>
              <span class="crt-row" :class="{ warn: ctxLevel !== 'ok' }">{{ gaugeFootHint }}</span>
            </div>
          </div>
          <div class="chat-toolbar" style="display:none">
            <button class="wb-btn tiny" @click="setupOpen = true" title="创作设置：流式传输 / 角色 / 测试对话">⚙️ 创作设置</button>
          </div>
          <div v-if="output" class="rf-head">
            <span>💬 追问润色</span>
            <span class="rf-hint">基于「第 {{ activeRound }} 轮」结果改，不重跑首轮</span>
          </div>
          <!-- 【2026-09-28】原来的底部「↳ 接着问」整条 quick_actions 栏已下线：
               官方形态是建议向紧贴**每条 assistant 消息**下方（见 .qa-row），
               放在输入框上方会让"这条建议属于哪一轮回答"变得无从判断。 -->
          <div v-if="quickActions.length && !running" class="qa-tip">
            <span class="qa-label">↳ 接着问：点上方某条回答下方的建议按钮，或直接在下方输入你的要求</span>
          </div>
          <div class="chat-box" :class="{ 'is-first': !output }">
            <!-- WorkBuddy 对齐 · 机器人头像在输入框右上角 -->
            <div v-if="!output" class="wb-buddy" title="创作工坊 AI 助手">
              <svg viewBox="0 0 120 120" width="64" height="64">
                <circle cx="60" cy="60" r="50" fill="#fff" stroke="#e5e5e5" stroke-width="2"/>
                <circle cx="45" cy="55" r="6" fill="#00d4ff"/>
                <circle cx="75" cy="55" r="6" fill="#00d4ff"/>
                <path d="M45 80 Q60 90 75 80" stroke="#00d4ff" stroke-width="3" fill="none" stroke-linecap="round"/>
              </svg>
            </div>
            <textarea
              v-if="!output"
              v-model="text"
              class="chat-area"
              :disabled="running"
              :placeholder="mode === '自由' ? '描述你想要的创作方向…' : '今天帮你做些什么？@添加上下文，/调用技能与指令'"
              @keydown="onChatKeydown"
            ></textarea>
            <textarea
              v-else
              v-model="refineText"
              class="chat-area"
              :disabled="running || (!canRefine && !atRefineLimit)"
              :placeholder="canRefine ? '追问 / 润色，例如：把头发改成红色 / 换成雪天…' : refineHint"
              @keydown="onChatKeydown"
            ></textarea>
            <!-- ＋ 技能展开器（2026-09-21 用户要求：顶部栏技能下沉到输入框，点「＋」查看已有技能） -->
            <div class="cb-tools">
              <div class="sk-exp">
                <button
                  type="button"
                  class="cb-plus"
                  :class="{ on: skillsOpen }"
                  :aria-expanded="skillsOpen ? 'true' : 'false'"
                  :aria-label="'展开查看已有技能（技能 ' + currentSkills.length + ' 项 / 连接器 ' + currentMcp.length + ' 项）'"
                  :title="'已有技能：技能 ' + currentSkills.length + ' 项 · 连接器 ' + currentMcp.length + ' 项（由角色「' + activeRoleName + '」决定）'"
                  @click.stop="skillsOpen = !skillsOpen"
                >
                  <span class="cb-plus-ico">{{ skillsOpen ? '×' : '＋' }}</span>
                  <span v-if="capCount" class="cb-plus-n">{{ capCount }}</span>
                </button>
                <div v-if="skillsOpen" class="sk-pop" @click.stop>
                  <div class="skp-head">
                    <span class="skp-title">已有技能</span>
                    <span class="skp-role">{{ activeRoleName }}</span>
                  </div>
                  <div class="skp-sec">
                    <div class="skp-label">⚡ 技能 <span class="skp-n">{{ currentSkills.length }}</span></div>
                    <div v-if="currentSkills.length" class="skp-chips">
                      <span
                        v-for="s in currentSkills"
                        :key="s.skill_id"
                        class="ro-sk"
                        :title="s.desc || s.name"
                      >{{ s.name }}</span>
                    </div>
                    <div v-else class="skp-empty">该角色未启用技能</div>
                  </div>
                  <div class="skp-sec">
                    <div class="skp-label">🔌 连接器 <span class="skp-n">{{ currentMcp.length }}</span></div>
                    <div v-if="currentMcp.length" class="skp-chips">
                      <span
                        v-for="m in currentMcp"
                        :key="m.server_id"
                        class="ro-mc"
                        :title="m.note || m.name"
                      >🔌 {{ m.name }}</span>
                    </div>
                    <div v-else class="skp-empty">该角色未绑定连接器</div>
                  </div>
                  <!-- 【技能运行时】/skill 斜杠触发说明（对齐自由画布：技能可显式点名触发，
                       且只生效一轮，下一条消息不再自动加载） -->
                  <div class="skp-sec">
                    <div class="skp-label">⚡ 显式触发（/skill）</div>
                    <div class="skp-hint">
                      输入框里以 <code>/</code> + 技能名开头即可点名调用，例如
                      <code>/场景拆分</code>；触发后**只在本轮生效**，下一条消息不再自动加载。
                    </div>
                  </div>
                  <div class="skp-foot">
                    <span v-if="presetLocked" class="skp-lock" :title="PRESET_LOCK_TIP">🔒 预设已锁定</span>
                    <button type="button" class="wb-btn tiny" @click="skillsOpen = false; openMarket()">🛒 技能市场</button>
                    <button type="button" class="wb-btn tiny" @click="skillsOpen = false; openRoleEditor()">🎭 角色设置</button>
                  </div>
                </div>
              </div>
            </div>
            <!-- WorkBuddy 对齐 · 模型选择下拉 -->
            <button class="chat-model-select" title="选择模型">
              ⚡快速 ▼
            </button>
            <button
              v-if="!output"
              class="chat-send"
              :disabled="running || !canStart"
              @click="openConfirm"
              title="开始创作（Enter 发送 · Shift+Enter 换行）"
            >↑</button>
            <button
              v-else-if="!atRefineLimit"
              class="chat-send"
              :disabled="running || !canRefine || !refineText.trim()"
              @click="submitRefine"
              title="发送追问（Enter 发送 · Shift+Enter 换行）"
            >↑</button>
            <button
              v-else-if="atRefineLimit"
              class="chat-send warn"
              :disabled="running || !refineText.trim()"
              @click="submitRefine(true)"
              title="已达轮次上限，仍可强制继续（旧轮次将自动压缩，上下文可能变长）"
            >⚠</button>
          </div>
          <div v-if="output && !canRefine && !running" class="rf-hint">{{ refineHint }}</div>
        </section>

        <!-- WorkBuddy 底部免责声明 -->
        <div class="wb-disclaimer">内容由 AI 生成，请核实重要信息</div>

        <!-- 会话指标已迁移到思考流每轮 AI 消息的「已完成(N步)」折叠区（见 .steps-detail），不再底部聚合 -->

        <!-- 创作设置（模型 / 流式传输 / 角色 / 测试对话）已改为顶部「⚙️ 创作设置」弹窗，
             模型下拉单独提到顶部工具栏，底部不再堆叠（用户要求去臃肿）。 -->
      </main>

      <!-- 创作设置弹窗：流式传输 / 角色 / 测试对话（模型下拉已提到顶部工具栏单独放） -->
      <div v-if="setupOpen" class="wb-mask" @click="setupOpen = false">
        <div class="wb-dialog creative-setup-dialog" @click.stop>
          <div class="dlg-head">
            <h3>创作设置</h3>
            <button class="dlg-close" @click="setupOpen = false" aria-label="关闭">×</button>
          </div>
          <div class="dlg-body">
            <div class="su-row">
              <label class="su-label">流式传输</label>
              <label class="su-switch" :title="streaming ? '边生成边显示' : '生成完一次性显示'">
                <input type="checkbox" v-model="streaming" />
                <span class="su-track" :class="{ on: streaming }"><i></i></span>
                <span class="su-switch-text">{{ streaming ? '已开启（边生成边显示）' : '已关闭（生成完再显示）' }}</span>
              </label>
            </div>
            <div class="su-row">
              <button class="wb-btn tiny" @click="openRoleEditorFromSetup">🎭 角色</button>
              <button class="wb-btn tiny" @click="openTestFromSetup">🧪 测试对话</button>
              <button class="wb-btn tiny" :disabled="modelsLoading" @click="loadModels">{{ modelsLoading ? '获取中…' : '刷新模型列表' }}</button>
            </div>
            <div class="su-note">模型与密钥统一读取「设置 → 在线 LLM」；当前模型：<b>{{ chatModel || currentModel || '未选择' }}</b></div>
          </div>
        </div>
      </div>

      <!-- 右栏：画布节点流 -->
      <aside class="wb-right" :class="{ collapsed: !rightOpen }">
        <div class="rb-tabs">
          <button class="rb-tab" :class="{ active: rightTab === 'artifacts' }" @click="rightTab = 'artifacts'">产物</button>
          <button class="rb-tab" :class="{ active: rightTab === 'files' }" @click="rightTab = 'files'">文件</button>
          <button class="rb-tab" :class="{ active: rightTab === 'changes' }" @click="rightTab = 'changes'">变更</button>
          <button class="rb-tab" :class="{ active: rightTab === 'preview' }" @click="rightTab = 'preview'">预览</button>
        </div>

        <!-- 产物 tab：画布节点列表（原有内容） -->
        <div v-show="rightTab === 'artifacts'" class="rb-pane">
          <section class="wb-canvas">
            <div v-if="!nodes.length" class="wb-canvas-empty">
              <div class="big">🎬</div>
              <p>输入主题 / 拖入图片，开始你的第一次创作</p>
              <p class="sub">画布会随创作实时点亮：主题 → 词库检索 → 思考 → 提示词</p>
            </div>
            <ol class="wb-nodes">
              <template v-for="(n, i) in nodes" :key="n.node_id">
                <li v-if="roundStart(n, i)" class="wb-round-div"><span>— 第 {{ roundOf(n) }} 轮 —</span></li>
                <li class="wb-node" :class="[nodeCls(n), n.node_type === 'AI思考' ? 'nd-think' : (n.node_type === '意图解析' ? 'nd-intent' : '')]" @click="onNodeClick(n)">
                  <span class="node-ico">{{ NODE_META[n.node_type]?.icon || '•' }}</span>
                  <div class="node-main">
                    <div class="node-title">
                      <button class="nd-caret" :class="{ collapsed: expandedNode !== n.node_id }" :title="expandedNode === n.node_id ? '折叠详情' : '展开详情'" @click.stop="toggleNodeDetail(n)">›</button>
                      <span>{{ n.title || n.node_type }}</span>
                    </div>
                    <div v-if="n.node_type === '提示词产出'" class="node-prompt">
                      <template v-if="(n.content_snapshot?.scope || 'image') === 'image'">
                        {{ clipText((n.content_snapshot?.groups || [])[0]?.en || n.content_snapshot?.prompt_en || n.content_snapshot?.prompt_zh || '') }}
                      </template>
                      <template v-else-if="n.content_snapshot?.scope === 'script'">
                        {{ clipText('剧本：' + (n.content_snapshot?.logline || (n.content_snapshot?.scenes || []).map(s => '场' + s.no + '：' + s.action).join('；') || '')) }}
                      </template>
                      <template v-else>
                        {{ clipText('分镜：' + (n.content_snapshot?.logline || (n.content_snapshot?.shots || []).map(s => '镜' + s.no + '：' + s.action).join('；') || '')) }}
                      </template>
                    </div>
                    <div v-else-if="n.node_type === '词库检索'" class="node-sub">
                      {{ n.content_snapshot?.result?.hit ? '命中 ' + (n.content_snapshot.result.hits?.length || 0) + ' 条' : '未命中' }}
                    </div>
                    <div v-if="expandedNode === n.node_id" class="node-detail" @click.stop>
                      <template v-if="n.node_type === '主题输入'">
                        <div class="nd-row"><span>主题</span>{{ n.content_snapshot?.text }}</div>
                        <div v-if="n.content_snapshot?.mode" class="nd-row"><span>模式</span>{{ n.content_snapshot.mode }}</div>
                      </template>
                      <template v-else-if="n.node_type === 'AI思考'">
                        <pre class="nd-pre">{{ n.content_snapshot?.text }}</pre>
                      </template>
                      <template v-else-if="n.node_type === '意图解析'">
                        <div class="nd-row" v-for="(v, k) in (n.content_snapshot?.elements || {})" :key="k" v-show="v">
                          <span>{{ { subject: '主体', action: '动作', scene: '场景', style: '风格', mood: '情绪', audience: '受众' }[k] || k }}</span>{{ v }}
                        </div>
                        <div v-if="n.content_snapshot?.note" class="nd-warn">{{ n.content_snapshot.note }}</div>
                      </template>
                      <template v-else-if="n.node_type === '词库检索'">
                        <div class="nd-row"><span>查询</span>{{ n.content_snapshot?.query }}</div>
                        <div v-if="n.content_snapshot?.result?.hit" class="nd-tags">
                          <span v-for="h in (n.content_snapshot.result.hits||[])" :key="h.zh+'|'+h.en" class="nd-hit">{{ h.zh }} <i>{{ h.en }}</i> <em v-if="h.category">{{ h.category }}</em></span>
                        </div>
                        <div v-else class="nd-warn">未命中{{ n.content_snapshot?.result?.missing?.zh ? '：'+n.content_snapshot.result.missing.zh : '' }}</div>
                      </template>
                      <template v-else-if="n.node_type === '提示词产出' && (n.content_snapshot?.scope || 'image') === 'image'">
                        <div class="nd-row"><span>中文</span>{{ n.content_snapshot?.prompt_zh }}</div>
                        <pre class="nd-pre">{{ n.content_snapshot?.prompt_en }}</pre>
                        <div v-if="n.content_snapshot?.negative" class="nd-row nd-neg"><span>负面</span>{{ n.content_snapshot.negative }}</div>
                        <div v-if="(n.content_snapshot.variants||[]).length" class="nd-row"><span>变体</span>{{ n.content_snapshot.variants.length }} 个</div>
                        <button class="wb-btn tiny" @click="copyNodePrompt(n)">📋 复制英文</button>
                      </template>
                      <template v-else-if="n.node_type === '提示词产出' && n.content_snapshot?.scope === 'script'">
                        <div class="nd-row" v-if="n.content_snapshot?.logline"><span>梗概</span>{{ n.content_snapshot.logline }}</div>
                        <div class="nd-block" v-if="(n.content_snapshot?.scenes||[]).length">分场</div>
                        <div v-for="s in (n.content_snapshot?.scenes||[])" :key="s.no" class="nd-pre">场{{ s.no }} {{ s.location }} {{ s.time }}：{{ s.action }}<template v-if="s.dialogue">｜{{ s.dialogue }}</template></div>
                        <button class="wb-btn tiny" @click="copyNodePrompt(n)">📋 复制全文</button>
                      </template>
                      <template v-else-if="n.node_type === '提示词产出'">
                        <div class="nd-row" v-if="n.content_snapshot?.logline"><span>梗概</span>{{ n.content_snapshot.logline }}</div>
                        <div class="nd-block" v-if="(n.content_snapshot?.shots||[]).length">分镜</div>
                        <div v-for="s in (n.content_snapshot?.shots||[])" :key="s.no" class="nd-pre">镜{{ s.no }} {{ s.shot_type }} {{ s.camera }}：{{ s.action }}<template v-if="s.dialogue">｜{{ s.dialogue }}</template></div>
                        <button class="wb-btn tiny" @click="copyNodePrompt(n)">📋 复制全文</button>
                      </template>
                      <template v-else-if="n.node_type === '出图生成'">
                        <pre class="nd-pre">{{ JSON.stringify(n.content_snapshot?.params||{}, null, 2) }}</pre>
                      </template>
                      <template v-else-if="n.node_type === '上下文压缩'">
                        <div class="nd-row"><span>压缩</span>已把 {{ n.content_snapshot?.dropped }} 条历史消息摘要化（第 {{ n.content_snapshot?.round_no }} 轮前）</div>
                        <div class="nd-row"><span>效果</span>腾出上下文，早期主题/设定不再丢失</div>
                      </template>
                      <template v-else-if="n.node_type === '记忆更新'">
                        <div class="nd-row nd-muted"><span>已写入</span>{{ n.content_snapshot?.count }} 条核心记忆（跨会话永久）</div>
                        <div v-for="(f, i) in (n.content_snapshot?.facts || [])" :key="i" class="nd-fact">
                          <b>{{ f.split('：')[0] }}</b>{{ f.slice(f.indexOf('：') + 1) }}
                        </div>
                      </template>
                      <template v-else>
                        <pre class="nd-pre">{{ JSON.stringify(n.content_snapshot||{}, null, 2) }}</pre>
                      </template>
                    </div>
                  </div>
                </li>
              </template>
            </ol>
          </section>
        </div>

        <!-- 文件 tab（演示数据） -->
        <div v-show="rightTab === 'files'" class="rb-pane">
          <div class="rb-empty">
            <div class="big">📁</div>
            <p>本次任务生成的文件会显示在这里</p>
            <p class="sub">演示：暂无文件</p>
          </div>
        </div>

        <!-- 变更 tab（演示数据） -->
        <div v-show="rightTab === 'changes'" class="rb-pane">
          <div class="rb-empty">
            <div class="big">📝</div>
            <p>文件变更历史会显示在这里</p>
            <p class="sub">演示：暂无变更</p>
          </div>
        </div>

        <!-- 预览 tab（演示数据） -->
        <div v-show="rightTab === 'preview'" class="rb-pane">
          <div class="rb-empty">
            <div class="big">🌐</div>
            <p>内置浏览器预览会显示在这里</p>
            <p class="sub">演示：暂无预览</p>
          </div>
        </div>
      </aside>
    </div>

    <!-- 会话库抽屉 -->
    <transition name="slide">
      <div v-if="libOpen" class="wb-lib-mask" @click.self="libOpen = false">
        <div class="wb-lib">
          <div class="lib-head">
            <h3>会话库</h3>
            <button class="wb-btn primary tiny" @click="newSession">＋ 新会话</button>
            <input v-model="libSearch" class="lib-search" placeholder="搜索…" />
          </div>
          <div class="lib-groups">
            <div v-for="g in groupedSessions" :key="g.label" class="lib-group">
              <div class="lib-glabel">{{ g.label }}（{{ g.items.length }}）</div>
              <div
                v-for="s in g.items"
                :key="s.session_id"
                class="lib-item"
                :class="{ active: s.session_id === currentSid }"
                @click="openSession(s.session_id)"
              >
                <div class="li-title">{{ s.title }}</div>
                <div class="li-meta">
                  <span :class="['li-status', 'st-' + s.status]">{{ s.status }}</span>
                  <span class="li-time">{{ fmtTime(s.updated_at) }}</span>
                </div>
                <div class="li-menu">
                  <button title="重命名" @click.stop="libRename(s)">✎</button>
                  <button title="归档" @click.stop="libArchive(s)">📦</button>
                  <button title="导出" @click.stop="libExport(s)">⬇</button>
                  <button title="删除" @click.stop="libDelete(s)">🗑</button>
                </div>
              </div>
            </div>
            <div v-if="!sessions.length" class="wb-empty">还没有会话，点「＋新创作」开始</div>
          </div>
        </div>
      </div>
    </transition>

    <!-- 角色编辑已由 RoleEditorModal 组件承担（分屏式，接 /creative/roles 多角色库）-->

    <!-- 测试对话窗口：验证模型是否可用 -->
    <transition name="slide">
      <div
        v-if="testOpen"
        class="wb-mask"
        @click.self="testOpen = false"
        @keydown.esc="testOpen = false"
      >
        <div class="wb-dialog">
          <div class="dlg-head">
            <h3>🧪 测试对话</h3>
            <button class="wb-btn tiny" @click="testOpen = false">✕</button>
          </div>
          <div class="dlg-body">
            <label class="fl">
              <span class="fl-label">测试消息</span>
              <input v-model="testMsg" class="wb-input" placeholder="发一句测试消息" />
            </label>
            <div class="fl">
              <span class="fl-label">使用模型</span>
              <div class="tm-val">{{ chatModel || '（未选择，将用设置里的默认模型）' }}</div>
            </div>
            <div class="fl">
              <span class="fl-label">流式传输</span>
              <div class="tm-val">{{ streaming ? '开启（边生成边显示）' : '关闭（生成完再显示）' }}</div>
            </div>
            <button class="wb-btn primary" :disabled="testRunning" @click="runTestChat">
              {{ testRunning ? '测试中…' : '发送测试' }}
            </button>
            <div v-if="testResult" class="test-out" :class="{ bad: !testResult.ok }">
              <div class="to-row">
                <b>{{ testResult.ok ? '✅ 模型可用' : '❌ 模型不可用' }}</b>
                <span class="to-dur">耗时 {{ testResult.wall_ms }} ms</span>
              </div>
              <div v-if="testResult.ok" class="to-row">回复模型：{{ testResult.model }}</div>
              <div v-if="testResult.ok" class="to-content">{{ testResult.content }}</div>
              <div v-else class="to-err">{{ testResult.error }}</div>
            </div>
          </div>
        </div>
      </div>
    </transition>
  </div>

    <!-- 角色分屏编辑器（M1：多角色库 + 试运行）-->
    <RoleEditorModal
      v-model:visible="roleEditorOpen"
      :role-id="roleEditorId"
      @saved="onRoleSaved"
      @deleted="onRoleDeleted"
    />

    <!-- 创作确认弹窗（对标自由画布 aichat confirm 卡：角色/模式/模型/阶段链/提示词预览 + 取消/存草稿/确认）-->
    <transition name="fade">
      <div v-if="confirmOpen" class="cf-mask" @mousedown.self="confirmOpen = false" @keydown.esc="confirmOpen = false" tabindex="-1">
        <div class="cf-dlg" role="dialog" aria-modal="true">
          <div class="cf-head">
            <span class="cf-title">🎬 创作确认</span>
            <button class="wb-btn tiny" @click="confirmOpen = false">✕</button>
          </div>
          <div class="cf-body">
            <div class="cf-row"><span class="cf-k">创作角色</span><span class="cf-v">{{ activeRoleName || '（默认）' }}</span></div>
            <div class="cf-row"><span class="cf-k">创作模式</span><span class="cf-v">{{ mode }}</span></div>
            <div class="cf-row"><span class="cf-k">使用模型</span><span class="cf-v">{{ chatModel || currentModel || '（设置页默认模型）' }}</span></div>
            <div class="cf-row cf-chain">
              <span class="cf-k">预计阶段</span>
              <span class="cf-v cf-steps">
                <span class="cf-node">主题输入</span><span class="cf-arrow">→</span>
                <span class="cf-node">意图解析</span><span class="cf-arrow">→</span>
                <span class="cf-node">词库检索</span><span class="cf-arrow">→</span>
                <span class="cf-node">词条命中/缺失</span><span class="cf-arrow">→</span>
                <span class="cf-node">提示词产出</span><span class="cf-arrow">→</span>
                <span class="cf-node">出图生成</span>
              </span>
            </div>
            <div class="cf-row cf-prompt">
              <span class="cf-k">创作内容</span>
              <span class="cf-v">
                <template v-if="mode === '自由'">（自由模式：无主题约束，AI 自由发挥）</template>
                <template v-else>{{ text || '（空主题）' }}</template>
              </span>
            </div>
          </div>
          <div class="cf-foot">
            <button class="wb-btn" @click="confirmOpen = false">取消</button>
            <button class="wb-btn" @click="confirmOpen = false" title="保留当前输入，稍后创作">存为草稿</button>
            <button class="wb-btn primary" :disabled="!canStart" @click="confirmStart">确认创作</button>
          </div>
        </div>
      </div>
    </transition>

    <!-- 技能市场抽屉（Phase 4：本地技能库市场，对标自由画布技能社区；
         约束：远程 plaza 在 official_canvas/ 对 AI 只读，无法扩展，故落地为本地端点市场）-->
    <transition name="fade">
      <div v-if="marketOpen" class="mk-mask" @mousedown.self="marketOpen = false" @keydown.esc="marketOpen = false" tabindex="-1">
        <div class="mk-drawer" role="dialog" aria-modal="true">
          <div class="mk-head">
            <span class="mk-title">🛒 技能市场</span>
            <span class="mk-sub">本会话激活 · 角色「{{ activeRoleName }}」口径筛选</span>
            <button class="wb-btn tiny" @click="marketOpen = false" aria-label="关闭技能市场">✕</button>
          </div>
          <div v-if="marketLoading" class="mk-loading">加载中…</div>
          <div v-else class="mk-body">
            <div v-if="!marketSkills.length" class="mk-empty">暂无可用的本地技能</div>
            <div
              v-for="sk in marketSkills"
              :key="sk.skill_id"
              class="mk-item"
              :class="{ dim: !scopeMatch(sk), on: activatedSkills.includes(sk.skill_id) }"
            >
              <div class="mk-item-top">
                <span class="mk-name">⚡ {{ sk.name }}</span>
                <button
                  type="button"
                  class="wb-btn tiny"
                  :class="{ primary: !activatedSkills.includes(sk.skill_id) }"
                  :disabled="presetLocked && !activatedSkills.includes(sk.skill_id)"
                  :title="(presetLocked && !activatedSkills.includes(sk.skill_id)) ? '预设已锁定，请新建会话后再激活' : ''"
                  @click="toggleMarketSkill(sk)"
                >{{ activatedSkills.includes(sk.skill_id) ? '已激活 · 取消' : '激活' }}</button>
              </div>
              <div class="mk-desc">{{ sk.desc || sk.description || '（无描述）' }}</div>
              <div v-if="!scopeMatch(sk)" class="mk-scope-note">⚠ 角色口径不匹配（{{ activeRoleScope || '未设置' }}），仍可激活</div>
            </div>
          </div>
        </div>
      </div>
    </transition>

    <!-- 成品 Markdown 查看侧边栏（折叠展开式浮层：position:fixed，展开不改变页面原有长宽高）-->
    <transition name="fade">
      <div
        v-if="mdViewerOpen"
        class="mdv-mask"
        @mousedown.self="mdViewerOpen = false"
        @keydown.esc="mdViewerOpen = false"
        tabindex="-1"
      >
        <aside
          class="mdv-drawer"
          :class="{ dragging: mdvDragging }"
          :style="mdvWidth ? { width: mdvWidth + 'px' } : null"
          role="dialog"
          aria-modal="true"
          :aria-label="'成品文件查看 ' + mdViewerOid"
        >
          <!-- 左缘拖拽手柄：调整宽度，上限 = 视口半屏（用户 2026-09-28 要求） -->
          <span
            class="mdv-resize"
            role="separator"
            aria-orientation="vertical"
            :aria-valuenow="mdvWidth || undefined"
            aria-label="拖拽调整侧边栏宽度"
            title="拖拽调整宽度（最大半屏）"
            @pointerdown.stop.prevent="mdvResizeStart"
          ></span>
          <header class="mdv-head">
            <span class="mdv-title">📄 成品文件</span>
            <span class="mdv-oid">{{ mdViewerOid }}.md</span>
            <button
              class="wb-btn tiny"
              :title="mdvWidth > 640 ? '收窄侧边栏' : '加宽侧边栏'"
              :aria-pressed="mdvWidth > 640 ? 'true' : 'false'"
              @click="mdvToggleWide"
            >⇔ {{ mdvWidth > 640 ? '窄' : '宽' }}</button>
            <button class="wb-btn tiny" title="复制全文" @click="copyMdFile">⧉ 复制</button>
            <button class="wb-btn tiny" title="下载 Markdown" @click="downloadMdFile">⬇ 下载</button>
            <button class="wb-btn tiny" title="折叠（关闭）" aria-label="关闭" @click="mdViewerOpen = false">✕</button>
          </header>
          <div v-if="mdViewerLoading" class="mdv-loading">加载中…</div>
          <article v-else class="mdv-body">
            <div v-if="!mdViewerBlocks.length" class="mdv-empty">（空文件）</div>
            <template v-for="(b, i) in mdViewerBlocks" :key="'md' + i">
              <h2 v-if="b.t === 'h1'" class="mdv-h1">{{ b.text }}</h2>
              <h3 v-else-if="b.t === 'h2'" class="mdv-h2">{{ b.text }}</h3>
              <h4 v-else-if="b.t === 'h3'" class="mdv-h3">{{ b.text }}</h4>
              <hr v-else-if="b.t === 'hr'" class="mdv-hr" />
              <pre v-else-if="b.t === 'code'" class="mdv-code"><code>{{ b.text }}</code></pre>
              <blockquote v-else-if="b.t === 'quote'" class="mdv-quote">
                <span v-for="(p, j) in mdInline(b.text)" :key="j"><b v-if="p.b">{{ p.t }}</b><template v-else>{{ p.t }}</template></span>
              </blockquote>
              <div v-else-if="b.t === 'li'" class="mdv-li">•&nbsp;<span v-for="(p, j) in mdInline(b.text)" :key="j"><b v-if="p.b">{{ p.t }}</b><template v-else>{{ p.t }}</template></span></div>
              <p v-else class="mdv-p">
                <span v-for="(p, j) in mdInline(b.text)" :key="j"><b v-if="p.b">{{ p.t }}</b><template v-else>{{ p.t }}</template></span>
              </p>
            </template>
          </article>
        </aside>
      </div>
    </transition>

    <!-- 技能产物查看浮层（对齐自由画布 output_artifacts：产物可定位、可点开） -->
    <transition name="fade">
      <div v-if="artifactModal" class="art-mask" @mousedown.self="closeArtifactModal" @keydown.esc="closeArtifactModal" tabindex="-1">
        <div class="art-dlg" role="dialog" aria-modal="true" :aria-label="artifactModal.title">
          <div class="art-head">
            <span class="art-title">📎 {{ artifactModal.title }}</span>
            <button class="wb-btn tiny" @click="closeArtifactModal">✕</button>
          </div>
          <div class="art-body"><pre>{{ artifactModal.content }}</pre></div>
        </div>
      </div>
    </transition>

    <!-- 记忆与上下文面板（M3 核心记忆 / 本会话仪表 / M4 笔记） -->
    <transition name="fade">
      <div v-if="memOpen" class="mem-mask" @mousedown.self="closeMemory" @keydown.esc="closeMemory" tabindex="-1">
        <div class="mem-dlg">
          <div class="mem-head">
            <span class="mem-title">🧠 记忆与上下文</span>
            <button class="wb-btn tiny" @click="closeMemory">✕</button>
          </div>
          <div class="mem-tabs">
            <button :class="{ on: memTab === 'core' }" @click="memTab = 'core'">核心记忆</button>
            <button :class="{ on: memTab === 'session' }" @click="memTab = 'session'">本会话</button>
            <button :class="{ on: memTab === 'notes' }" @click="memTab = 'notes'">笔记</button>
          </div>
          <div class="mem-body">
            <!-- 核心记忆（跨会话永久） -->
            <div v-if="memTab === 'core'" class="mem-core">
              <div class="mc-bar">
                <span class="mc-stat">已用 ≈ {{ coreTokens }} / 2000 tokens</span>
                <button class="wb-btn tiny" @click="startNewCore">＋ 新增块</button>
              </div>
              <div v-if="coreEditing" class="mc-edit">
                <input v-model="coreForm.block_id" class="wb-input" :disabled="coreForm.existing" placeholder="块 ID（唯一，如 user_profile）" />
                <input v-model="coreForm.title" class="wb-input" placeholder="标题" />
                <textarea v-model="coreForm.content" class="wb-input" rows="4" placeholder="内容（用户偏好 / 项目设定 / 风格禁忌…）"></textarea>
                <label class="mc-pin"><input type="checkbox" v-model="coreForm.pinned" /> 置顶（超预算也保留）</label>
                <div class="mc-edit-actions">
                  <button class="wb-btn primary tiny" @click="saveCore">保存</button>
                  <button class="wb-btn tiny" @click="cancelCore">取消</button>
                </div>
              </div>
              <div v-for="b in coreItems" :key="b.block_id" class="mc-item" :class="{ pinned: b.pinned }">
                <div class="mci-top">
                  <span class="mci-title">{{ b.title }}</span>
                  <span class="mci-id">{{ b.block_id }}</span>
                  <span v-if="b.pinned" class="mci-pin">📌</span>
                </div>
                <div class="mci-content">{{ b.content || '（空）' }}</div>
                <div class="mci-meta">来源 {{ b.source }} · {{ fmtTime((b.updated_at || 0) * 1000) }}</div>
                <div class="mci-actions">
                  <button class="wb-btn tiny" @click="editCore(b)">编辑</button>
                  <button class="wb-btn tiny" @click="delCore(b)">删除</button>
                </div>
              </div>
              <div v-if="!coreItems.length && !coreEditing" class="wb-empty">暂无核心记忆，点击下方「新增块」沉淀跨会话的偏好/设定</div>
            </div>

            <!-- 本会话上下文仪表 -->
            <div v-else-if="memTab === 'session'" class="mem-session">
              <!-- 上下文使用指示器：百分比 + 已用/预算 + 剩余（接近阈值变色） -->
              <div class="ms-gauge" :class="ctxLevel">
                <div class="msg-top">
                  <b>{{ ctxPct }}%</b>
                  <span class="msg-text">{{ fmtTok(ctxUsed) }} / {{ fmtTok(ctxBudget) }} 上下文已使用</span>
                  <span class="msg-remain">剩余 {{ fmtTok(ctxRemain) }}</span>
                </div>
                <div class="msg-bar"><i :style="{ width: Math.min(100, ctxPct) + '%' }" /></div>
                <div class="msg-foot">
                  <span v-if="ctxLevel === 'danger'">⚠ 即将超预算，下次创作会自动压缩旧轮次（或点下方「立即压缩」）</span>
                  <span v-else-if="ctxLevel === 'warn'">接近压缩阈值，可提前压缩以腾出空间</span>
                  <span v-else>空间充足 · 超预算时会自动把旧轮次摘要化</span>
                </div>
              </div>
              <div class="ms-stats">
                <div><b>{{ ctxStats.messages }}</b><span>条消息</span></div>
                <div><b>{{ ctxStats.tokens_est }}</b><span>估算 token</span></div>
                <div><b>{{ ctxStats.compress_count }}</b><span>次压缩</span></div>
                <div><b>{{ ctxStats.notes }}</b><span>条笔记</span></div>
                <div><b>{{ ctxStats.summary_len }}</b><span>字摘要</span></div>
                <div v-if="ctxStats.summary_until_round"><b>第{{ ctxStats.summary_until_round }}轮</b><span>已压缩到</span></div>
              </div>
              <div class="ms-compact">
                <button class="wb-btn primary tiny" :disabled="!currentSid || memBusy" @click="doCompact">
                  {{ memBusy ? '压缩中…' : '🗜 立即压缩' }}
                </button>
                <span class="ms-hint">把旧轮次摘要化腾出上下文（创作超预算会自动压缩）</span>
              </div>
              <div class="ms-summary">
                <div class="ms-sum-h">滚动摘要（可手动编辑，跨轮次保留上下文）</div>
                <textarea v-model="summaryDraft" class="wb-input" rows="6" placeholder="尚无摘要"></textarea>
                <button class="wb-btn tiny" :disabled="!summaryDraft.trim() || memBusy" @click="saveSummary">保存摘要</button>
                <span v-if="memSummarySaved" class="ms-ok">已保存 ✓</span>
              </div>
            </div>

            <!-- 笔记（本会话） -->
            <div v-else class="mem-notes">
              <div class="mn-bar">
                <input v-model="noteDraft" class="wb-input" placeholder="写一条笔记，回车添加" @keyup.enter="addNote" />
                <button class="wb-btn primary tiny" :disabled="!noteDraft.trim() || memBusy" @click="addNote">＋ 笔记</button>
              </div>
              <div v-for="n in noteItems" :key="n.note_id" class="mn-item" :class="{ pinned: n.pinned }">
                <div class="mni-content">
                  <span v-if="n.source === 'auto'" class="mni-auto" title="本会话结束由 AI 自动提炼">自动</span>{{ n.content }}
                </div>
                <div class="mni-meta">第{{ n.round_no }}轮 · {{ fmtTime((n.updated_at || 0) * 1000) }} <span v-if="n.pinned">· 📌 置顶（进上下文）</span> <span v-else-if="n.source === 'auto'">· AI 自动</span></div>
                <div class="mni-actions">
                  <button class="wb-btn tiny" @click="toggleNotePin(n)">{{ n.pinned ? '取消置顶' : '置顶' }}</button>
                  <button class="wb-btn tiny" @click="delNote(n)">删除</button>
                </div>
              </div>
              <div v-if="!noteItems.length" class="wb-empty">暂无笔记</div>
            </div>
          </div>
        </div>
      </div>
    </transition>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useConfirm } from '../../composables/useConfirm'
import { usePersistedState } from '../../composables/usePersist.js'
import * as API from '../../api'
import { ws } from '../../ws'
import { setPendingPromptT2i } from '../../modules/shared/promptToT2iIntent.js'
import RoleEditorModal from './RoleEditorModal.vue'

const confirm = useConfirm()
const router = useRouter()

// ---- 节点视觉映射（手册 10 类节点）----
const NODE_META = {
  主题输入: { icon: '📥' }, 意图解析: { icon: '🧠' }, 词库检索: { icon: '🔎' },
  词条命中: { icon: '📖' }, 词条缺失: { icon: '⚠️' }, AI思考: { icon: '🧠' },
  提示词产出: { icon: '📝' }, 出图生成: { icon: '🎨' }, 词条变更: { icon: '🔄' },
  成品: { icon: '🖼' }, 上下文压缩: { icon: '🗜' }, 记忆更新: { icon: '💡' },
}

const currentSid = ref(null)
const current = ref(null)
const nodes = computed(() => (current.value?.nodes || []).slice().sort((a, b) => a.seq - b.seq))
const records = computed(() => (current.value?.records || []).slice().sort((a, b) => a.seq - b.seq))
const outputs = computed(() => (current.value?.outputs || []).slice().sort((a, b) => a.seq - b.seq))

const titleDraft = ref('未命名创作')
const mode = ref('主题')
const text = ref('')
const running = ref(false)
const runningSince = ref(0)        // 本轮创作开始时间戳（用于超时兜底，避免"点了没反应"）
// 【修复·超时误报】超时判定必须基于「多久没有新进展」而非「总耗时超过 3 分钟」：
// 当前模型（如 glm-5-3-flash）单次流式调用可达 60~120s，整轮创作多步串行必然超过 3 分钟，
// 按总耗时判会把「仍在正常生成」误报成「已挂起」（真实案例 cs_ecb1b5f597ea4d30：
// 后端 11:23 起持续产出、11:25 仍收到 116s 的模型响应，前端却在 11:26 弹「创作超时」）。
const lastActivityAt = ref(0)      // 最近一次收到「本会话新进展」的时间戳（WS 事件 / 轮询发现变化）
const refineTimedOut = ref(false)   // 已弹过超时提示，轮询防重复弹
const followLatest = ref(true)
const expanded = ref(null)
// 用户手动折叠某条「正在流式」记录时记下来，避免 watch(liveRids) 在下一个 delta 把它重新强制展开
// （修复：思考流气泡默认展开、点折叠无效）。该覆盖不跨记录生效——新记录进入流式即解除。
const manualCollapsedLive = ref(null)
// OSS（Vercel ai-elements Reasoning）风格：用户手动展开过某条记录后，流结束的「延迟自动收起」
// 不会把它收起——用户意图优先于自动逻辑（hasEverStreamedRef 同款 guard 思路）。
const userPinned = ref(null)
const AUTOCLOSE_DELAY = 1000            // 流式全部结束 ~1s 后自动收起，让用户看清刚生成完的内容
let autoCloseTimer = null
const expandedNode = ref(null)
const activeVariant = ref(0)

// ===== 记忆与上下文面板（M3/M4）=====
const memOpen = ref(false)
const memTab = ref('core')
const memBusy = ref(false)
const memSummarySaved = ref(false)
// 核心记忆
const coreItems = ref([])
const coreEditing = ref(false)
const coreForm = reactive({ block_id: '', title: '', content: '', pinned: false, existing: false })
// 会话仪表
const ctxStats = reactive({
  messages: 0, tokens_est: 0, compress_count: 0, notes: 0,
  summary_len: 0, summary_until_round: 0,
  max_context_tokens: 24000, remaining: 0, used_pct: 0,
})
const summaryDraft = ref('')

// ===== 上下文使用指示器（顶栏徽标 + 本会话 Tab 进度条）=====
// token 数字格式化：125500 → "125.5K"，900 → "900"（与截图一致的紧凑写法）
function fmtTok(n) {
  n = Math.max(0, Math.round(Number(n) || 0))
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M'
  if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K'
  return String(n)
}
const ctxBudget = computed(() => Math.max(1, Number(ctxStats.max_context_tokens) || 24000))
const ctxUsed = computed(() => Math.max(0, Number(ctxStats.tokens_est) || 0))
const ctxPct = computed(() => Math.min(100, Math.round((ctxUsed.value * 100 / ctxBudget.value) * 10) / 10))
const ctxRemain = computed(() => Math.max(0, ctxBudget.value - ctxUsed.value))
// 分级配色：<60 正常 / 60-85 提醒 / ≥85 危险（接近自动压缩阈值）
const ctxLevel = computed(() => (ctxPct.value >= 85 ? 'danger' : ctxPct.value >= 60 ? 'warn' : 'ok'))
const ctxTip = computed(() => {
  const tip = `已用 ${ctxPct.value}% · ${fmtTok(ctxUsed.value)} / ${fmtTok(ctxBudget.value)}，剩余 ${fmtTok(ctxRemain.value)}`
  return ctxLevel.value === 'danger'
    ? tip + ' · 即将触发自动压缩（旧轮次摘要化）'
    : ctxLevel.value === 'warn' ? tip + ' · 接近压缩阈值' : tip
})

// 进度圈（底部输入栏右上角）：圆环周长与偏移
const RING_C = 2 * Math.PI * 15.5 // viewBox 36, r=15.5 → ≈97.39
const ringOffset = computed(() => RING_C * (1 - Math.min(100, ctxPct.value) / 100))
const gaugeFootHint = computed(() => (
  ctxLevel.value === 'danger' ? '⚠ 即将超预算，下次创作会自动压缩旧轮次（旧轮次摘要化）'
    : ctxLevel.value === 'warn' ? '接近压缩阈值，可提前在记忆面板手动压缩'
      : '空间充足 · 超预算时会自动把旧轮次摘要化'))
const ringOpen = ref(false) // 进度圈详情显隐：hover/focus 显示（触摸设备 tap 先触发 mouseenter）
function openMemorySessionTab() { memTab.value = 'session'; openMemory() }

// 轻量拉取上下文用量（顶栏徽标用）；静默失败，不打扰用户
async function loadCtxGauge() {
  if (!currentSid.value) return
  try {
    const r = await API.creativeSessionContext(currentSid.value)
    if (r && r.stats) Object.assign(ctxStats, r.stats)
  } catch (_) { /* 仪表失败不影响创作，静默 */ }
}
// 笔记
const noteItems = ref([])
const noteDraft = ref('')

// 中文为主时粗略估算 token（与后端 est_tokens 同思路，仅面板展示用）
function estTok(s) {
  if (!s) return 0
  const cn = (s.match(/[一-龥]/g) || []).length
  return Math.ceil(cn * 1.5 + (s.length - cn) / 4)
}
const coreTokens = computed(() => coreItems.value.reduce((a, b) => a + estTok(b.content || ''), 0))

async function openMemory() {
  memOpen.value = true
  memSummarySaved.value = false
  await loadCore()
  if (memTab.value === 'session') await loadMemSession()
  if (memTab.value === 'notes') await loadNotes()
}
function closeMemory() { memOpen.value = false }

async function loadCore() {
  try {
    const r = await API.creativeMemoryCoreList()
    coreItems.value = (r.items || []).slice().sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0) || (b.updated_at || 0) - (a.updated_at || 0))
  } catch (e) { confirm.alertError({ title: '加载核心记忆失败', message: e.message || String(e) }) }
}
function startNewCore() {
  coreEditing.value = true
  coreForm.block_id = ''
  coreForm.title = ''
  coreForm.content = ''
  coreForm.pinned = false
  coreForm.existing = false
}
function editCore(b) {
  coreEditing.value = true
  coreForm.block_id = b.block_id
  coreForm.title = b.title
  coreForm.content = b.content || ''
  coreForm.pinned = !!b.pinned
  coreForm.existing = true
}
function cancelCore() { coreEditing.value = false }
async function saveCore() {
  if (!coreForm.block_id.trim()) { confirm.alertError({ title: '缺少块 ID', message: '请填写唯一块 ID（如 user_profile）' }); return }
  if (!coreForm.content.trim() && !coreForm.title.trim()) { confirm.alertError({ title: '内容为空', message: '核心记忆内容不能为空' }); return }
  try {
    await API.creativeMemoryCoreUpsert({
      block_id: coreForm.block_id.trim(), title: coreForm.title.trim(),
      content: coreForm.content, pinned: coreForm.pinned ? 1 : 0, source: 'user',
    })
    coreEditing.value = false
    await loadCore()
  } catch (e) { confirm.alertError({ title: '保存失败', message: e.message || String(e) }) }
}
async function delCore(b) {
  const ok = await confirm.open({ title: '删除核心记忆', message: '确定删除「' + b.title + '」？该操作不可撤销。', danger: true })
  if (ok !== true) return
  try { await API.creativeMemoryCoreDelete(b.block_id); await loadCore() }
  catch (e) { confirm.alertError({ title: '删除失败', message: e.message || String(e) }) }
}

async function loadMemSession() {
  if (!currentSid.value) return
  try {
    const r = await API.creativeSessionContext(currentSid.value)
    Object.assign(ctxStats, r.stats || {})
    const rec = await API.creativeSessionGet(currentSid.value)
    summaryDraft.value = (rec && rec.summary) || ''
  } catch (e) { confirm.alertError({ title: '加载会话仪表失败', message: e.message || String(e) }) }
}
async function doCompact() {
  if (!currentSid.value) return
  memBusy.value = true
  try {
    const r = await API.creativeSessionCompact(currentSid.value, { force: 1 })
    Object.assign(ctxStats, (r.stats) || {})
    confirm.alertInfo({ title: '压缩完成', message: '已压缩 ' + (r.dropped || 0) + ' 条旧消息，摘要 ' + (r.summary_len || 0) + ' 字' })
  } catch (e) { confirm.alertError({ title: '压缩失败', message: e.message || String(e) }) }
  finally { memBusy.value = false }
}
async function saveSummary() {
  if (!currentSid.value) return
  memBusy.value = true
  try {
    await API.creativeSessionSummarySet(currentSid.value, { summary: summaryDraft.value })
    memSummarySaved.value = true
    setTimeout(() => (memSummarySaved.value = false), 2000)
  } catch (e) { confirm.alertError({ title: '保存摘要失败', message: e.message || String(e) }) }
  finally { memBusy.value = false }
}

async function loadNotes() {
  if (!currentSid.value) return
  try {
    const r = await API.creativeSessionNotes(currentSid.value)
    noteItems.value = (r.items || []).slice().sort((a, b) => (b.pinned ? 1 : 0) - (a.pinned ? 1 : 0) || (b.updated_at || 0) - (a.updated_at || 0))
  } catch (e) { confirm.alertError({ title: '加载笔记失败', message: e.message || String(e) }) }
}
async function addNote(roundNo = 0, recordId = '') {
  if (!currentSid.value) { confirm.alertError({ title: '无活动会话', message: '请先开始一次创作' }); return }
  const c = noteDraft.value.trim()
  if (!c) return
  try {
    await API.creativeSessionNoteAdd(currentSid.value, { content: c, round_no: roundNo, record_id: recordId })
    noteDraft.value = ''
    await loadNotes()
  } catch (e) { confirm.alertError({ title: '添加笔记失败', message: e.message || String(e) }) }
}
// 记录卡片「📝 记笔记」：打开面板并切到笔记 Tab，预填来自该轮
async function noteFromRecord(r) {
  memTab.value = 'notes'
  memOpen.value = true
  await loadNotes()
  noteDraft.value = (r && (r.summary || r.full_text || '').replace(/\s+/g, ' ').slice(0, 200)) || ''
}
async function delNote(n) {
  try { await API.creativeSessionNoteDelete(currentSid.value, n.note_id); await loadNotes() }
  catch (e) { confirm.alertError({ title: '删除失败', message: e.message || String(e) }) }
}
async function toggleNotePin(n) {
  try { await API.creativeSessionNoteUpdate(currentSid.value, n.note_id, { pinned: n.pinned ? 0 : 1 }); await loadNotes() }
  catch (e) { confirm.alertError({ title: '操作失败', message: e.message || String(e) }) }
}
// 切换 Tab 懒加载
watch(memTab, async (t) => {
  if (!memOpen.value) return
  if (t === 'core') await loadCore()
  else if (t === 'session') await loadMemSession()
  else if (t === 'notes') await loadNotes()
})
// 成品区（剧本卡/画面卡/分镜卡）是否折叠：**默认展开**——画面卡本身就是交付物，
// 默认折叠会让用户只看到「画面卡」标题行、以为"没有产出/没变化"（2026-09-16 修）。
// 仍保留 ▴ 手动折叠；每轮新产出时自动重新展开。
// 成品浮层默认折叠（2026-09-28 修复：ref(false)=默认展开的浮层以 z-index:10 盖住思考流
// 下半部并吞掉该区域滚轮，与模板注释「默认折叠到底部一行（避免遮住思考流）」相悖；
// 展开思考步骤条后用户上翻正被它挡住 → 按注释本意改为默认折叠，点 ▴ 仍可展开）
const isOutputCollapsed = ref(true)
const libOpen = ref(false)
const libSearch = ref('')
// M5 会话库全文搜索：关键词非空时调用后端（标题 + 召回索引命中），结果合并进分组
const libSearchExtra = ref([])
watch(libSearch, async (q) => {
  const kw = (q || '').trim()
  if (!kw) { libSearchExtra.value = []; return }
  try {
    const r = await API.creativeSessionSearch(kw)
    libSearchExtra.value = (r.items || []).filter((s) => s.title)
  } catch (e) { libSearchExtra.value = [] }
})
const sessions = ref([])
const thinkBox = ref(null)
const thinkEnd = ref(null)   // 思考流底部哨兵（scrollIntoView 兜底）
const refineText = ref('')
let wsUnsub = null
let pollTimer = null

// REDUN-01：WS 不可靠时，创作中用轮询兜底，保证节点/记录/最终产物可见
function sessionSig() {
  // 会话「进展指纹」：状态 / 轮次 / 节点数 / 记录数 / 成品数 / 更新时间，任一变化=有新进展。
  const c = current.value
  if (!c) return ''
  return [c.status, c.round_no || 0, (c.nodes || []).length, (c.records || []).length,
    (c.outputs || []).length, c.updated_at || ''].join('|')
}
// 空闲多久算「挂起」：默认 3 分钟，可用 localStorage['wn_creative_idle_ms'] 覆盖（自动化测试用小值加速）。
function idleTimeoutMs() {
  const v = Number(localStorage.getItem('wn_creative_idle_ms'))
  return Number.isFinite(v) && v > 0 ? v : 180000
}
function startPolling() {
  stopPolling()
  pollTimer = setInterval(async () => {
    if (!currentSid.value || !running.value) { stopPolling(); return }
    // 【修复·失败可见】只有「连续 3 分钟没有任何新进展」才算挂起（原实现按总耗时判，
    // 会把慢模型的正常长任务误报超时）。WS 事件与轮询发现变化都会刷新 lastActivityAt。
    if (lastActivityAt.value && !refineTimedOut.value
        && Date.now() - lastActivityAt.value > idleTimeoutMs()) {
      refineTimedOut.value = true
      running.value = false
      stopPolling()
      followLatest.value = false
      stopFollowPump()
      confirm.alertError({
        title: '创作超时',
        message: '模型已 3 分钟没有任何新进展（无新节点 / 记录），可能已挂起。\n\n请点「停止」后重新点击「开始 / 追问」再试一次。',
      })
      return
    }
    const before = sessionSig()
    try { await loadSession(currentSid.value, false) } catch {}
    // 轮询兜底发现后端仍在推进（WS 黑洞场景）→ 视为有进展，重新计时。
    if (sessionSig() !== before) lastActivityAt.value = Date.now()
  }, 3000)
}
function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

const canStart = computed(() => !!text.value.trim() || mode.value === '自由')

const statusCls = computed(() => 'st-' + (current.value?.status || '草稿'))
const lastNodeType = computed(() => (nodes.value.length ? nodes.value[nodes.value.length - 1].node_type : ''))

// ===== 顶部预设锁定（2026-09-17 用户要求）=====
// 语义：预设（角色 / 技能 / 模式）是**会话级**的——后端 /start 把 role_id + mode 写进会话行，
// 之后追问 /refine 一律按会话绑定的角色拼 system prompt（agent.build_system_prompt(role_id=会话行)）。
// 因此会话一旦开始过对话，前台必须把预设锁住，否则用户会以为「换了角色、链路也跟着换了」，
// 实际并没有。模型下拉**不锁**：同一轮创作要能随时换模型重试（用户明确要求）。
const PRESET_LOCK_TIP =
  '本会话已开始对话：预设（角色 / 技能 / 模式）已锁定，避免中途换预设导致口径漂移。\n' +
  '模型下拉不受限制，可随时切换模型重试。\n' +
  '如需更换预设：点「＋ 新创作」新建会话后再改。'
// 「已对话」判定：① 有思考流记录（用户提问 / AI 思考 / 工具 / 命中 / 缺失 / 输出）
// ② 或状态已非草稿（打开一条历史会话即命中 → 预设按该会话实际用的角色/模式锁定展示）。
// 注意：只有画布节点不算「已经对话」——手动改词条（词条变更节点）不产生记录，
// 也还没跑过任何一轮创作，此时用户仍应能调预设。
const hasConversation = computed(() => {
  const s = current.value
  if (!s) return false
  if ((s.records || []).length) return true
  const st = (s.status || '草稿').trim()
  return st !== '' && st !== '草稿'
})
// 创作进行中同样锁定：此刻改预设必然与已提交的会话参数不一致
const presetLocked = computed(() => hasConversation.value || running.value)
// 点锁定徽标：给出一条明确出路（新建会话），而不是让用户对着灰控件猜
async function onPresetLockClick() {
  const go = await confirm.open({
    title: '预设已锁定',
    message: '本会话已开始对话，预设（角色 / 技能 / 模式）已锁定，模型可随时切换。\n是否新建一个会话以更换预设？',
    confirmText: '新建会话',
    cancelText: '保持锁定',
  })
  if (go) await newSession()
}

// ---- 追问润色可用性（与后端 agent.can_refine 同一套规则，避免前后端判定漂移）----
const MAX_REFINE_ROUNDS = 8
const canRefine = computed(() => {
  const st = current.value?.status
  if (st !== '已完成' && st !== '中断') return false
  return (Number(current.value?.round_no) || 0) < MAX_REFINE_ROUNDS
})
// 达追问轮次上限、但会话已完成/中断 → 仍可「仍要追问」（手册 §6.6 / M6，有压缩兜底）
const atRefineLimit = computed(() => {
  const st = current.value?.status
  return (st === '已完成' || st === '中断') &&
         (Number(current.value?.round_no) || 0) >= MAX_REFINE_ROUNDS
})
const refineHint = computed(() => {
  const st = current.value?.status || '草稿'
  if (atRefineLimit.value) {
    return `已达 ${MAX_REFINE_ROUNDS} 轮，建议「＋新创作」另起会话（已有摘要会自动带入）；` +
           `也可点「⚠ 仍要追问」继续（旧轮次将自动压缩，上下文可能变长）`
  }
  return `完成一次创作后可追问（当前状态：${st}）`
})

// ---- 多轮迭代：轮次（方案 B）----
// 轮次以节点/记录的 round_no 为准（旧数据为 0，统一按 1 处理）。
function roundOf(n) {
  return Number(n?.round_no) || 1
}
const roundList = computed(() => {
  // 轮次取「画布节点 ∪ 思考流记录」：中断在追问途中的会话可能只落了记录没落节点，
  // 只算节点会漏掉新一轮（表现为看不到第 N 轮徽标）。
  // 【修复·轮次跳号】round_no 为 0/空（旧会话首轮数据）统一按第 1 轮计，
  // 避免思考流显示「第 0 轮」；后端 refine 现在连续 +1，新会话也不会跳号。
  const set = new Set(nodes.value.map(roundOf))
  for (const r of records.value) {
    set.add(Number(r.round_no) || 1)
  }
  return [...set].sort((a, b) => a - b)
})
const roundCount = computed(() => roundList.value.length)
const activeRound = ref(1)
function roundStart(n, i) {
  // 该节点是新一轮的第一个节点时插入分隔（仅多轮时显示）
  if (roundCount.value <= 1) return false
  return i === 0 || roundOf(n) !== roundOf(nodes.value[i - 1])
}
function switchRound(r) {
  activeRound.value = r
  activeVariant.value = 0
  expandedNode.value = null
}
// 轮次变化时跟随最新一轮（用户手动切回历史轮次后，除非他又回到最新轮，否则不打扰）
let prevMaxRound = 1
watch(roundList, (list) => {
  if (!list.length) { prevMaxRound = 1; return }
  const max = list[list.length - 1]
  if (activeRound.value > max || !list.includes(activeRound.value)
      || activeRound.value === prevMaxRound) {
    activeRound.value = max
  }
  prevMaxRound = max
})

// ---- 成品（提示词产出节点优先，否则从工具记录派生）----
// 多轮时按当前选中轮次取该轮的「提示词产出」节点（可切回看历史轮次）
const promptNode = computed(() => {
  const list = nodes.value.filter((n) => n.node_type === '提示词产出')
  if (!list.length) return null
  return list.filter((n) => roundOf(n) === activeRound.value).pop() || list[list.length - 1]
})
// 每轮新产出（成品节点变化）自动展开成品区：保证用户立刻看到新的画面卡，
// 而不是盯着一个折叠的标题行以为"没产出"（2026-09-16）。
// 【2026-09-28 细化】仅「创作过程中的新产出」才自动展开；加载/切换历史会话不再自动展开
// （展开的浮层 z-index:10 盖住思考流下半部并吞掉滚轮，正是用户报「展开思考流后滚动不了、
// 看不到被遮挡消息」的另一根因）。默认折叠 + 加载抑制，创作体验不变。
let suppressOutAutoExpand = false
watch(() => currentSid.value, () => { suppressOutAutoExpand = true })
watch(() => promptNode.value?.node_id, (id) => {
  if (!id) return
  if (suppressOutAutoExpand) { suppressOutAutoExpand = false; return }
  isOutputCollapsed.value = false
})
const output = computed(() => {
  const snap = promptNode.value?.content_snapshot || {}
  const scope = snap.scope || 'image'
  if (scope === 'image' && (snap.prompt_en || snap.prompt_zh || (snap.groups || []).length)) return snap
  if (scope === 'script' && (snap.logline || (snap.scenes || []).length || (snap.beats || []).length)) return snap
  if (scope === 'plan' && (snap.logline || (snap.shots || []).length)) return snap
  return null
})
// 角色 scope 决定成品区渲染形态（修复 bug A：剧本/分镜角色不再显示画面卡）
const scope = computed(() => output.value?.scope || 'image')
const isImage = computed(() => scope.value === 'image')
const isScript = computed(() => scope.value === 'script')
const isPlan = computed(() => scope.value === 'plan')
const cardTitle = computed(() => ({ image: '画面卡', script: '剧本卡', plan: '分镜卡' }[scope.value] || '成品'))
// ---- 剧本/分镜卡「梗概」防御（2026-09-17 真实事故）----
// 历史数据里后端曾把「整篇回答（连里面的原始 JSON 代码块一起）」当梗概存进 logline，
// 前端原样渲染会铺出 2000px 巨物、把整个思考流盖住（用户："这啥玩意"）。
// 这里统一清洗（剥代码块/裸 JSON/markdown）并默认折叠，展开也限高。
function cleanLogline(raw) {
  let s = String(raw || '')
  s = s.replace(/```[\s\S]*?```/g, ' ')                 // 代码块（含结构化 JSON）
  s = s.split('\n').filter((ln) => {
    const t = ln.trim()
    if (!t) return true
    if (/^[{}\[\]"]/.test(t)) return false               // 裸 JSON 行
    if (/^"(logline|scenes|beats|shots|characters|used_tags|missing_tags)"\s*:/.test(t)) return false
    return true
  }).join('\n')
  s = s.replace(/^#+\s*/gm, '').replace(/\*\*/g, '').replace(/^[-*+]\s+/gm, '')
  return s.replace(/\s+/g, ' ').trim()
}
const LOGLINE_MAX = 160
const loglineText = computed(() => cleanLogline(output.value?.logline))
const loglineClamped = computed(() => loglineText.value.length > LOGLINE_MAX)
const loglineBrief = computed(() => (loglineClamped.value
  ? loglineText.value.slice(0, LOGLINE_MAX - 1).trim() + '…'
  : loglineText.value))
const loglineExpanded = ref(false)
watch(loglineText, () => { loglineExpanded.value = false })
const variantList = computed(() => {
  const o = output.value
  if (!o) return []
  // 优先用后端从「自由回答」里提取的多组提示词（groups）；无则回退旧的单图+变体结构
  const gs = o.groups || []
  if (gs.length) {
    return gs.map((g, i) => ({
      label: gs.length > 1 ? String(i + 1) : '主图',
      title: g.title || '',
      zh: g.zh || '',
      en: g.en || '',
      negative: g.negative || '',
    }))
  }
  const list = [{ label: '主图', zh: o.prompt_zh, en: o.prompt_en, negative: o.negative }]
  ;(o.variants || []).forEach((v, i) => {
    list.push({ label: String.fromCharCode(65 + i), zh: '', en: v, negative: o.negative })
  })
  return list
})

// ---- 命中词 / 缺词：从提示词产出节点汇总（权威），工具记录兜底 ----
const usedTags = computed(() => {
  const o = output.value
  if (o?.used_tags?.length) return o.used_tags
  const map = new Map()
  for (const r of records.value) {
    if (r.type === '工具' && r.tool_data?.hit) {
      for (const h of r.tool_data.hits || []) {
        if (h.zh || h.en) map.set(h.zh + '|' + h.en, { zh: h.zh, en: h.en, category: h.category, tag_id: h.tag_id })
      }
    }
  }
  return [...map.values()]
})
// ---- 命中词按分类分组（避免平铺臃肿；折叠只认 caret 按钮）----
const usedTagGroups = computed(() => {
  const g = new Map()
  for (const t of usedTags.value) {
    const c = (t.category || '').trim() || '未分类'
    if (!g.has(c)) g.set(c, [])
    g.get(c).push(t)
  }
  return [...g.entries()].map(([category, items]) => ({ category, items }))
})
// 折叠态按「分类名」记（Set 便于 O(1) 判断），默认全部展开
const collapsedCats = ref(new Set())
function toggleCat(c) {
  const s = new Set(collapsedCats.value)
  if (s.has(c)) s.delete(c)
  else s.add(c)
  collapsedCats.value = s
}

// ---- 缺词按分类分组（同命中词，保持一致体验）----
const missingTagGroups = computed(() => {
  const g = new Map()
  for (const m of missingTags.value) {
    const c = (m.category || '').trim() || '未分类'
    if (!g.has(c)) g.set(c, [])
    g.get(c).push(m)
  }
  return [...g.entries()].map(([category, items]) => ({ category, items }))
})
const collapsedMiss = ref(new Set())
function toggleMiss(c) {
  const s = new Set(collapsedMiss.value)
  if (s.has(c)) s.delete(c)
  else s.add(c)
  collapsedMiss.value = s
}

const missingTags = computed(() => {
  const o = output.value
  if (o?.missing_tags?.length) return o.missing_tags
  const map = new Map()
  for (const r of records.value) {
    if (r.type === '工具' && r.tool_data?.missing) {
      const m = r.tool_data.missing
      map.set(m.zh, { ...m })
    }
  }
  return [...map.values()]
})

// ---- 会话库分组（今天 / 更早）----
const groupedSessions = computed(() => {
  const kw = libSearch.value.trim()
  let arr = sessions.value
  if (kw) {
    const local = arr.filter((s) => (s.title || '').includes(kw))
    const seen = new Set(local.map((s) => s.session_id))
    // 合并后端全文检索命中的会话（按标题 + 召回索引内容命中），去重
    for (const s of libSearchExtra.value) {
      if (!seen.has(s.session_id)) { seen.add(s.session_id); local.push(s) }
    }
    arr = local
  }
  const today = []
  const earlier = []
  const day = 86400
  const now = Math.floor(Date.now() / 1000)
  for (const s of arr) {
    if (now - (s.updated_at || 0) < day) today.push(s)
    else earlier.push(s)
  }
  const g = []
  if (today.length) g.push({ label: '今天', items: today })
  if (earlier.length) g.push({ label: '更早', items: earlier })
  return g
})

// ---- 工具函数 ----
function fmtTime(ts) {
  if (!ts) return ''
  const d = new Date(ts * 1000)
  const p = (n) => String(n).padStart(2, '0')
  return p(d.getHours()) + ':' + p(d.getMinutes())
}
function fmtDur(ms) {
  ms = Number(ms) || 0
  const s = Math.round(ms / 1000)
  const m = Math.floor(s / 60)
  const r = s % 60
  return m > 0 ? m + '分' + r + '秒' : r + '秒'
}

// ---- 生成中多阶段展示（对标自由画布 aichat 「已完成(N步)」徽标）----
// 把一轮内的 AI 处理记录归组为「步骤」：思考/工具/命中/缺失/决策。
// isFailedStep：工具调用失败（tool_data.hit===false）或显式 status==='failed' → 标红并单独计数。
// mergeRepeatedSteps：连续相同 label 的步骤合并为「label ×N」（移植自由画布 prepareThinkingSteps 语义）。
const STEP_TYPES = new Set(['思考', '工具', '命中', '缺失', '决策'])
function isFailedStep(r) {
  if (!r) return false
  if (r.status === 'failed') return true
  if (r.type === '工具') {
    const td = (r.tool_data && typeof r.tool_data === 'object') ? r.tool_data : {}
    if (td.hit === false) return true
  }
  return false
}
function stepLabel(r) {
  if (r.type === '工具') {
    const td = (r.tool_data && typeof r.tool_data === 'object') ? r.tool_data : {}
    const q = td.query ? '「' + td.query + '」' : ''
    return '工具·' + (td.name || 'search_dictionary') + q
  }
  return r.type // 思考 / 命中 / 缺失 / 决策
}
// 【对齐自由画布 aichat · 2026-09-28】官方 ThinkingStepItem 真值：
//   const COLLAPSE_THRESHOLD = 150
//   const m = d.content.length > 150
//   const x = m && !g ? d.content.slice(0, 150) + "..." : d.content
//   status: running → "⏳" / text-warning / border-l-2 border-warning
//           failed  → "❌" / text-error  / border-l-2 border-error
//           其它     → "✓" / text-primary
// 移植到步骤条：超长步骤在折叠态只显示前 150 字，点开才看全文（官方「简明扼要」的做法），
// 并补上官方的状态图标与左边框语义。
const STEP_COLLAPSE_THRESHOLD = 150
function stepBodyText(r) {
  if (r.type === '工具') {
    const td = (r.tool_data && typeof r.tool_data === 'object') ? r.tool_data : {}
    const s = String(td.summary || '').trim()
    if (s) return s
  }
  return String(r.full_text || r.summary || stepLabel(r))
}
// 状态图标：running ⏳ / failed ❌ / 完成 ✓（官方同款，颜色在 CSS 里，见 .step-ico.run/.fail）
function stepStatusIcon(r) {
  if (isLiveRec(r)) return '⏳'
  if (isFailedStep(r)) return '❌'
  return '✓'
}
function prepareThinkingSteps(records) {
  const steps = []
  for (const r of records) {
    if (!STEP_TYPES.has(r.type)) continue
    steps.push({ key: r.record_id, label: stepLabel(r), type: r.type, failed: isFailedStep(r) })
  }
  // 合并连续相同 label（失败步不参与合并，保持可见）
  const merged = []
  for (const s of steps) {
    const last = merged[merged.length - 1]
    if (last && last.label === s.label && !s.failed && !last.failed) last.count += 1
    else merged.push({ ...s, count: 1 })
  }
  const total = merged.length
  const failed = merged.filter((s) => s.failed).length
  return { steps: merged, total, done: total - failed, failed }
}
// ---- 【修复·2026-09-28】「点了开始/追问，要等十几秒才看到『思考中…』」----
// 根因：后端 /start 先跑一段**非流式** chat 做意图解析（实测 12.6s），这一阶段**不写任何
// creative_records**，而中栏「思考中…」的唯一来源是分组里的 live 记录。于是这段时间里
// records 为空 / 无 live 记录，界面要么停在空态文案、要么还挂着上一条「✅ 已完成(N步)」，
// 用户看到的就是「发完消息半天没反应」。
// 这里做**纯前端乐观标记**：running 且确实没有任何 live 记录时，把最后一组标成 live，
// 立刻显示「思考中…」。不伪造任何记录、不写后端、不改动既有会话数据与既有渲染逻辑。
const pendingLiveRound = computed(() => {
  if (!running.value) return -1
  const recs = records.value || []
  // 已有 live 记录（「生成中…」占位 / 流式 delta）→ 后端已在推流，无需乐观标记
  for (const r of recs) if (r && r.type !== '用户' && isLiveRec(r)) return -1
  // 一条记录都没有 → 首轮，交给中栏空态的「思考中…」提示（此处不凭空造分组）
  if (!recs.length) return -1
  // 取已有记录的最大轮次（= 屏幕上最后一组）
  let max = 1
  for (const r of recs) { const n = Number(r.round_no) || 1; if (n > max) max = n }
  return max
})
// ---- 【对齐官方 2026-09-28】每轮的 quick_actions / 落地信息（挂在对应 AI 消息下）----
// 官方在 SSE `result` / `quick_actions` 两个事件里把 quick_actions 塞进 assistant 消息体，
// 前端再逐条渲染到消息下方；本平台没有 SSE 消息体，quick_actions 随「输出」记录的 tool_data
// 落库（见 server/creative/agent.py:1221），故按轮次取本轮「输出」记录。取不到就是空（不伪造）。
function roundOutputRec(recs) {
  for (const r of recs) {
    if (!r || r.type !== '输出') continue
    const td = (r.tool_data && typeof r.tool_data === 'object') ? r.tool_data : null
    if (td) return { rec: r, td }
  }
  return null
}
function roundQuickActions(recs) {
  const hit = roundOutputRec(recs)
  if (!hit) return []
  // 来源①（官方优先级）：模型在输出 JSON 里给 quick_actions（官方 agent 流）。
  const raw = hit.td.quick_actions
  if (Array.isArray(raw)) {
    const list = raw
      .filter((x) => x && typeof x.label === 'string' && x.label.trim())
      .slice(0, 4)
      .map((x) => ({
        label: String(x.label).slice(0, 60),
        payload: (x && x.payload && typeof x.payload === 'object') ? x.payload : {},
        style: String((x && x.style) || 'default'),
      }))
    if (list.length) return list
  }
  // 来源②（官方剧本流的真实做法）：后端写死的「下一步」四选。
  // 官方 local_server.py:4660 起就是这么干的 —— `"label": "生成%s第二集剧本大纲" % title` 等四条
  // 固定文案，并非模型生成。本端模型提示词里没有 quick_actions 契约（模型不会给），
  // 若只等模型输出，这块会永远是空的；故按官方同款确定性派生，保证「建议向」真实可用。
  // 派生口径不越界：只给「接着往下做」的同义追问，不臆造本轮没产出的东西。
  const s = hit.td.scope || ''
  if (s === 'script') {
    return [
      { label: '生成下一集剧本大纲', payload: {} },
      { label: '完善主要角色详细设定', payload: {} },
      { label: '为这一集生成分镜脚本', payload: {} },
      { label: '生成核心场景的视觉参考图', payload: {} },
    ]
  }
  if (s === 'plan') {
    return [
      { label: '调整分镜节奏（更快/更慢）', payload: {} },
      { label: '补充每个镜头的运镜描述', payload: {} },
      { label: '生成关键镜头的画面参考', payload: {} },
      { label: '导出这一集的分镜成片', payload: {} },
    ]
  }
  // 画面角色没有「下一集」语义，只给同一轮内的变体/风格追问
  return [
    { label: '按这个思路再出一版', payload: {} },
    { label: '调整画面风格后重出', payload: {} },
    { label: '细化这一版的画面参数', payload: {} },
  ]
}
// 文件落地位置：官方把路径写进助手回复正文；这里取本轮真实落盘相对路径（无 path 就为空，不编造）
function roundLandedInfo(recs) {
  const hit = roundOutputRec(recs)
  if (!hit) return null
  const td = hit.td
  const p = String(td.file_path || '').trim()
  if (!p) return null
  return { path: p, oid: String(td.file_entity_id || '').trim(), scope: td.scope || '' }
}
// ---- 思考流按轮分组：每轮头部展示会话指标 + 本轮工具调用（替代底部聚合块）----
const roundGroups = computed(() => {
  const map = new Map()
  for (const r of records.value) {
    const rn = Number(r.round_no) || 1
    if (!map.has(rn)) {
      map.set(rn, { round: rn, recs: [], inT: 0, outT: 0, cache: 0, dur: 0, models: new Set(), tools: [] })
    }
    const g = map.get(rn)
    g.recs.push(r)
    g.inT += Number(r.in_tokens) || 0
    g.outT += Number(r.out_tokens) || 0
    g.cache += Number(r.cache_hit_tokens) || 0
    g.dur += Number(r.duration_ms) || 0
    if (r.model) g.models.add(r.model)
    // 本轮实际调用的工具（当前仅 search_dictionary；如实记录，不伪造 MCP/Skills 调用）
    if (r.type === '工具') {
      const td = (r.tool_data && typeof r.tool_data === 'object') ? r.tool_data : {}
      g.tools.push({
        name: td.name || 'search_dictionary',
        query: td.query || '',
        hit: td.hit !== false,
      })
    }
  }
  return [...map.values()]
    .sort((a, b) => a.round - b.round)
    .map((g) => ({
      round: g.round,
      records: g.recs,
      // 用户消息拆出为右侧聊天气泡，其余（思考/工具/输出/缺失）保持 AI 卡片流
      userRecs: g.recs.filter((r) => r.type === '用户'),
      aiRecs: g.recs.filter((r) => r.type !== '用户'),
      // aichat 形态拆分：步骤型记录（思考/工具/命中/缺失/决策）进「已完成(N步)」折叠区，
      // 回答/流式/产出里程碑留在消息正文（聊天主轴只留回答，不糊步骤卡）
      stepRecs: g.recs.filter((r) => r.type !== '用户' && STEP_TYPES.has(r.type) && !isLiveRec(r)),
      bodyRecs: g.recs.filter((r) => r.type !== '用户' && (!STEP_TYPES.has(r.type) || isLiveRec(r))),
      inT: g.inT,
      outT: g.outT,
      cache: g.cache,
      dur: g.dur,
      models: [...g.models],
      hit: g.inT ? g.cache / g.inT : 0,
      tools: g.tools,
      // 多阶段展示：把本轮 AI 处理记录归组为「步骤」（思考/工具/命中/缺失/决策），
      // 失败步过滤 + 连续同 label 合并（对标自由画布 aichat 「N步」徽标）
      steps: prepareThinkingSteps(g.recs),
      // 【对齐官方 2026-09-28】quick_actions 官方挂在**每一条 assistant 消息**下面
      // （官方 store：`(Ge||nt?.length)&&Ye.push({role:"assistant",...,quick_actions:Se.quick_actions})`），
      // 而不是全局一条。这里的 quick_actions 由模型在输出 JSON 里给出，随「输出」记录的
      // tool_data 一起落到本轮，按轮次归属 —— 与官方 quick_reply 消息挂到上一条 assistant 同义。
      qa: roundQuickActions(g.recs),
      // 【对齐官方 2026-09-28】文件落地位置说明（官方 local_server.py:4646 硬编码在回复正文里：
      // 「文档已保存在 **/剧本/第一集** 目录下，画布上也可直接查看和编辑。」），同样按轮次取本轮产出。
      landed: roundLandedInfo(g.recs),
      // 是否仍在流式生成（运行中步骤条显示「思考中…」并自动展开，完成后折叠成一行）
      // || pendingLiveRound：后端尚未落本轮第一条记录时的前端乐观 live（消除空白等待期）
      live: g.recs.some((r) => r.type !== '用户' && isLiveRec(r)) || g.round === pendingLiveRound.value,
    }))
})
// ---- 步骤条展开状态：流式进行中默认展开逐步骤；完成后折叠回「已完成(N步)」一行；用户手动开/关优先 ----
const stepsUserOpened = ref(new Set())
const stepsUserClosed = ref(new Set())
function roundStepsOpen(g) {
  if (stepsUserOpened.value.has(g.round)) return true
  if (stepsUserClosed.value.has(g.round)) return false
  return !!g.live
}
function toggleRoundSteps(rnd) {
  const g = roundGroups.value.find((x) => x.round === rnd)
  const open = g ? roundStepsOpen(g) : false
  if (open) {
    stepsUserClosed.value.add(rnd); stepsUserOpened.value.delete(rnd)
  } else {
    stepsUserOpened.value.add(rnd); stepsUserClosed.value.delete(rnd)
    // 展开步骤条 = 明确的「回看历史」意图：立即停掉自动跟随（否则 MO/跟随泵把视图钉回
    // 底部，被展开内容顶出去的前面消息永远看不到——用户报「展开后滚动不了」的根因之一），
    // 并把本轮消息顶部滚进视口，从步骤条开始从头阅读。
    followLatest.value = false
    stopFollowPump()
    nextTick(() => {
      const bar = document.querySelector('.ai-msg[data-round="' + rnd + '"] .steps-bar')
      if (bar) bar.scrollIntoView({ block: 'start', behavior: 'smooth' })
    })
  }
}
// ---- AI 卡片 IDE 风格：类型状态图标（对标编码助手输出布局）----
function typeIcon(r) {
  if (r.type === '工具') return (r.tool_data && r.tool_data.hit === false && !r.tool_data.error) ? '🔧' : '🔧'
  if (r.type === '思考') return '🧠'
  if (r.type === '输出') return '✨'
  if (r.type === '缺失') return '⚠️'
  return '•'
}
// ---- 思考时自动展开 / 完成后自动折叠 ----
// 判定"流式进行中"：以**后端真实哨兵** summary === '生成中…' 为准。
// 后端 agent.py 在流式分支创建记录即带 summary="生成中…"（L365），流式过程中只增量推
// full_text/reasoning/duration_ms，绝不改 summary；收尾 update_record 才把 summary 改成
// 真实摘要、duration_ms 写入耗时（L462）。故 summary 占位 = 正在流式，稳定可靠。
// 【2026-09-21 根因修复】旧判定依赖 duration_ms != null，但后端 duration_ms 恒为 0
// （绝不为 NULL：stream.py:84 把 None 归一为 0、sessions.add_record 默认 0）→ isLiveRec
// 在生产环境永远返回 false，整个 live 路径（自动展开 / ⟳ 生成中徽标 / .think.live 紫色脉冲 /
// 用户折叠覆盖）全是死代码，正是用户报「生成中气泡不自动展开」的真正原因。
function isLiveRec(r) {
  if (!r || r.type === '用户') return false
  return r.summary === '生成中…'
}
// ---- 【技能运行时·2026-09-28】技能记录与产物渲染（对齐自由画布 output_artifacts）----
// 后端在「技能」记录里回填了 used_skills / names / artifacts；这里只做只读渲染，
// 不做任何改写。老记录无这些字段时全部返回空，历史会话零变化。
function skillRawOf(r) {
  if (!r || r.type !== '技能') return null
  try {
    const o = JSON.parse(r.full_text || '{}')
    return (o && typeof o === 'object' && Object.keys(o).length) ? o : null
  } catch (e) { return null }
}
function skillNamesOf(r) {
  const o = skillRawOf(r)
  if (!o) return []
  if (Array.isArray(o.names) && o.names.length) return o.names
  return Array.isArray(o.used_skills) ? o.used_skills : []
}
function skillArtifactsOf(r) {
  const o = skillRawOf(r)
  if (!o) return []
  return Array.isArray(o.artifacts) ? o.artifacts : []
}
// 产物查看：本地轻量浮层（不引入新依赖，复用现有 confirm 的错误通道之外的独立 modal）
const artifactModal = ref(null)
function showSkillArtifact(r, a) {
  artifactModal.value = {
    title: (a.name || a.artifact_key || '技能产物'),
    content: String(a.content || ''),
  }
}
function closeArtifactModal() { artifactModal.value = null }

const liveRids = computed(() => records.value.filter(isLiveRec).map((r) => r.record_id))
function _liveSetEq(a, b) {
  if (a.length !== b.length) return false
  const s = new Set(a)
  return b.every((x) => s.has(x))
}
watch(liveRids, (arr, old) => {
  // 仅创作运行中干预展开态：有记录在流式 → 自动展开最新一条；
  // 全部完成（且无用户钉住）→ 延迟 ~1s 自动收起（OSS：流式自动开 / 停后自动关 / 用户优先）。
  if (!running.value) return
  if (autoCloseTimer) { clearTimeout(autoCloseTimer); autoCloseTimer = null }
  const last = arr.length ? arr[arr.length - 1] : null
  // 流式记录集合发生变化（新增/结束某条）→ 解除用户覆盖，让自动逻辑重新接管焦点
  // （用户针对旧记录的折叠/钉住意图不跨记录生效）
  if (old && !_liveSetEq(arr, old)) {
    manualCollapsedLive.value = null
    userPinned.value = null
  }
  if (last) {
    // 用户已手动折叠这条 live 记录 → 不强行重新展开（修复「点折叠无效、永远展开」）
    if (manualCollapsedLive.value !== last) {
      expanded.value = last
      // 自动展开同样要顶到底，否则新卡片出现在视口外
      if (followLatest.value) {
        nextTick(() => { autoScrollLive(last); scrollLatest() })
      }
    }
  } else if (!userPinned.value) {
    // OSS Reasoning：流全部结束后延迟 ~1s 自动收起，让用户看清刚生成完的内容；
    // 这 1s 内若用户手动展开了某条（userPinned）则不收起。
    autoCloseTimer = setTimeout(() => {
      autoCloseTimer = null
      if (!userPinned.value) expanded.value = null
    }, AUTOCLOSE_DELAY)
  }
})
// 思考流节点可能被 Vue 重建（新创作 / 切换会话）→ 重新绑定 MutationObserver，避免观察失效旧节点
watch(thinkBox, attachFollowObserver)
// ---- 历史提问（顶部右上角下拉）：本会话用户提问清单，点击跳转对应消息 ----
const histOpen = ref(false)
const userPrompts = computed(() => records.value.filter((r) => r.type === '用户'))
function promptText(r) {
  // 追问记录 summary 带「追问（第 N 轮）：」前缀，列表里保留以区分轮次
  const t = r.full_text || r.summary || ''
  return t.length > 46 ? t.slice(0, 46) + '…' : t
}
// 跳转/联动滚动：手动 rAF 补间把元素滚动到垂直居中。
// 不用浏览器原生 scrollIntoView({behavior:'smooth'}) —— 内容极高时其动画时长会超过
// 900ms，导致历史提问跳转断言超时；手动补间固定 ~280ms，既保留平滑手感又保证稳定落位。
let _scrollRaf = 0
function scrollRecToCenter(rid) {
  cancelAnimationFrame(_scrollRaf)
  const el = document.getElementById('rec-' + rid)
  if (!el) return
  // 找真正可滚动的祖先（与 scrollIntoView 选中的容器一致：think-list / wb-center / window），
  // 找不到可滚祖先则回落 window。否则直接写 .think-list.scrollTop 在 window 滚动时无效。
  let box = null
  let p = el.parentElement
  while (p) {
    const oy = getComputedStyle(p).overflowY
    if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight) { box = p; break }
    p = p.parentElement
  }
  const useWin = !box
  const getScroll = () => useWin ? (window.scrollY || document.documentElement.scrollTop) : box.scrollTop
  const getClientH = () => useWin ? window.innerHeight : box.clientHeight
  const getScrollH = () => useWin ? document.documentElement.scrollHeight : box.scrollHeight
  const setScroll = (v) => { if (useWin) window.scrollTo(0, v); else box.scrollTop = v }
  const boxRect = useWin ? { top: 0 } : box.getBoundingClientRect()
  const elRect = el.getBoundingClientRect()
  const from = getScroll()
  const to = from + (elRect.top - boxRect.top) - (getClientH() - elRect.height) / 2
  const clamped = Math.max(0, Math.min(to, getScrollH() - getClientH()))
  const dur = 280
  let t0 = 0
  const step = (ts) => {
    if (!t0) t0 = ts
    const pp = Math.min(1, (ts - t0) / dur)
    const e = pp < 0.5 ? 2 * pp * pp : 1 - Math.pow(-2 * pp + 2, 2) / 2 // easeInOutQuad
    setScroll(from + (clamped - from) * e)
    if (pp < 1) _scrollRaf = requestAnimationFrame(step)
  }
  _scrollRaf = requestAnimationFrame(step)
}
function jumpToPrompt(r) {
  histOpen.value = false
  expanded.value = r.record_id
  // 手动跳转 = 用户接管滚动：必须先停掉「自动跟随最新」（rAF 泵每帧强制滚到底，
  // 否则创作运行中点击历史提问会被立刻拉回底部，表现为"点了没跳转"）。
  followLatest.value = false
  stopFollowPump()
  nextTick(() => scrollRecToCenter(r.record_id))
}
function onDocClick(e) {
  if (histOpen.value && !e.target.closest('.hist-wrap')) histOpen.value = false
  // 「＋」技能展开器：点面板外任意处收起（同样沿用 hist-wrap 的轻量外部点击关闭模式）
  if (skillsOpen.value && !e.target.closest('.sk-exp')) skillsOpen.value = false
}
function nodeCls(n) {
  const s = (n.status || '完成')
  return { 'st-done': s === '完成', 'st-run': s === '进行中', 'st-warn': s === '警告', 'st-fail': s === '失败' }
}
function stateIco(s) {
  return { 完成: '✓', 进行中: '◌', 警告: '⚠', 失败: '✕' }[s] || '•'
}
function clipText(v) {
  if (!v) return ''
  return v.length > 80 ? v.slice(0, 80) + '…' : v
}

// ---- WS 实时（creative:{session_id}）----
function onWs(event, data) {
  if (!current.value) return
  // 仅处理当前会话的事件（session_done 带 session_id；节点/记录/成品事件不带，一律当前会话）
  if (data.session_id && data.session_id !== currentSid.value) return
  // 收到本会话任意 WS 事件 = 有新进展 → 刷新活动时间，避免慢模型的正常长任务被误判超时。
  lastActivityAt.value = Date.now()
  if (event === 'node_update') {
    upsertNode(data)
  } else if (event === 'record_append') {
    appendRecord(data)
  } else if (event === 'record_update') {
    updateRecord(data)
  } else if (event === 'output_ready') {
    upsertOutput(data)
  } else if (event === 'session_done') {
    running.value = false
    runningSince.value = 0
    lastActivityAt.value = 0
    stopPolling()
    followLatest.value = false // 生成结束：停止自动跟随，解除滚动锁定
    stopFollowPump()
    expanded.value = null // 会话收尾：思考流全部折叠回摘要（自动展开/折叠收尾兜底）
    manualCollapsedLive.value = null // 一并清除手动折叠覆盖，避免影响下一轮
    userPinned.value = null // 清除用户钉住，下一轮交给自动逻辑
    if (autoCloseTimer) { clearTimeout(autoCloseTimer); autoCloseTimer = null }
    loadCtxGauge() // 一轮结束：刷新顶栏上下文用量徽标（可能已自动压缩）
    // 中断/失败必须让用户看见原因（否则就是"点了没反应"）
    if (data.status === '中断' || data.status === '失败') {
      confirm.alertError({
        title: data.status === '失败' ? '创作失败' : '创作中断',
        message: (data.reason || '会话被中断，可在「追问润色」中继续，或点「＋新创作」重新开始。')
          + '\n\n可重新点击「追问」再试一次。',
      })
    }
    if (currentSid.value) loadSession(currentSid.value, false)
  }
  if (followLatest.value) nextTick(scrollLatest)
}
function upsertNode(d) {
  if (!current.value) return
  const i = current.value.nodes.findIndex((n) => n.node_id === d.node_id)
  if (i >= 0) current.value.nodes[i] = { ...current.value.nodes[i], ...d }
  else current.value.nodes.push(d)
}
function appendRecord(d) {
  if (!current.value) return
  if (current.value.records.some((r) => r.record_id === d.record_id)) return
  current.value.records.push(d)
  if (followLatest.value) nextTick(scrollLatest)
  // 新卡片刚挂载：滚到该卡片内部滚动区底部（防新 full_text 已在首批 delta 里就满）
  autoScrollLive(d.record_id)
}
// 流式传输：按 record_id 增量更新已有记录的字段（full_text / reasoning / 指标）
// —— 后端 chat_stream 每推一个 delta 都触发一次，前端思考流对应卡片实时刷新全文。
function updateRecord(d) {
  if (!current.value || !d.record_id) return
  const rec = current.value.records.find((r) => r.record_id === d.record_id)
  if (!rec) return  // 还没收到 record_append（极少见），忽略本次增量
  for (const k of ['full_text', 'reasoning', 'summary', 'model',
                   'duration_ms', 'in_tokens', 'out_tokens',
                   'cache_hit_tokens', 'hit_rate']) {
    if (d[k] !== undefined && d[k] !== null) rec[k] = d[k]
  }
  // 流式进行中累积：自动滚到卡片内部 th-live / th-reasoning / th-full 底部，
  // 让用户看到光标 ▌ 与最新生成的字（设计手册 §5「自动跟随最新」）。
  autoScrollLive(d.record_id)
  // 卡片变高后还要把外层思考流顶到底，否则新字长到视口外、用户仍需手动下滑
  if (followLatest.value) nextTick(scrollLatest)
}
// 轮询兜底合并：保留「正在流式」记录的本地累积 full_text/reasoning。
// 后端流式进行中只推 WS 不写库，DB 快照 full_text 为空；轮询每 3s 拉全量会把
// WebSocket 实时推送的字覆盖成空，导致「生成中…」一直空（表现为流式不生效）。
// 仅当本地该记录处于流式态（summary==="生成中…"）且确有本地累积时才保留，
// 否则以 DB 为准。bind=true（首次加载/切换会话/断线重连）不 merge，避免跨会话残留。
function mergeRecords(local, remote) {
  if (!local || !local.length) return remote
  const lmap = new Map(local.map((r) => [r.record_id, r]))
  return remote.map((r) => {
    const lr = lmap.get(r.record_id)
    if (lr && r.summary === '生成中…' && (lr.full_text || lr.reasoning)) {
      return { ...r, full_text: lr.full_text, reasoning: lr.reasoning }
    }
    return r
  })
}
// ---- 卡片内部自动滚动跟随（解决「流式字生成但卡片不滚，看不到光标」）
// .th-live（流式预览）、.th-reasoning（展开的模型思考）、.th-full（展开的全文）
// 都有 max-height + overflow-y:auto，内容超容器高度后内部滚动条出现。
// 每条 record_update 累积时强制滚到底，让用户始终看到光标 ▌ 在底部。
// （设计手册 §5「思考流默认自动跟随最新」。当前为简单版：始终跟随；
//  上滑暂停 + 📌「跟随最新」按钮属增强项，未实现不影响主诉求。）
const thinkCardRefs = ref({})
function setThinkRef(rid, el) {
  if (el) thinkCardRefs.value[rid] = el
  else delete thinkCardRefs.value[rid]
}
function autoScrollLive(rid) {
  if (!rid) return
  nextTick(() => {
    const art = thinkCardRefs.value[rid]
    if (!art) return
    // 只滚卡片内的流式文本区（.th-live/.th-reasoning/.th-full），让光标 ▌ 始终可见。
    // 外层整栏滚动统一交给 scrollLatest（双 rAF 绝对滚到底），避免这里增量 += 与 scrollLatest
    // 抢着滚导致「持续落后底部 ~200px」的体感（2026-09-10 二次复修）。
    art.querySelectorAll('.th-live, .th-reasoning, .th-full').forEach((el) => {
      el.scrollTop = el.scrollHeight
    })
  })
}
function upsertOutput(d) {
  if (!current.value) return
  const i = current.value.outputs.findIndex((o) => o.output_id === d.output_id)
  if (i >= 0) current.value.outputs[i] = d
  else current.value.outputs.push(d)
}
// 整思考流跟随最新：smooth=false 用于流式 delta（瞬时，避免每 token 排队抖动）；
// jumpLatest 传 true 让用户点的「📌 跟随最新」平滑滚下去（手动操作才 smooth）。
// 【2026-09-10 三次修正】.think-list 自身是唯一滚动容器（输入栏固定栏底布局），
// box.scrollTop=scrollHeight 即滚到最新；外层 .wb-center 已 overflow:hidden 不再滚动。
let lastUserScrollAt = 0
let lastTouchY = null        // 触摸上滑判定：记录上一次触点 Y（touchmove 无方向字段）
let followPumpId = 0
let lastPumpTop = -1         // 泵上次写入的 scrollTop：识别「拖滚动条」这类不触发 wheel/touchmove 的向上滚动
let thinkMO = null
let moTarget = null          // 当前 MO 观察的稳定父容器（.wb-center，永不被 Vue 重建）
let boundScrollBox = null    // 已绑定 scroll 监听的实时 .think-list（节点可能被重建需换绑）
let centerBoundEl = null     // 已绑定「用户滚动意图」监听的 .wb-center（卸载时须解绑，OPS-01）
// 【2026-09-21 修复·用户报「思考流滚动不了、看不到前面的信息」】用户滚动意图统一入口。
// 根因：跟随泵 followPump 每帧都写 lastAutoScrollAt，而 onScroll 原以
// `Date.now() - lastAutoScrollAt < 400` 过滤「程序化滚动」——用户滚动因此被一并吞掉，
// followLatest 永远关不掉，思考流被永久钉在底部（设计手册 §10② 要求「用户上滑 → 自动暂停跟随」）。
// 修法：上滑是「用户意图」，必须由独立事件直接判定，不能依赖 scroll 事件 + 时间窗过滤。
// 绑定在稳定父容器 .wb-center（.think-list 被 Vue 重建也不丢监听），事件冒泡自 .think-list。
function onUserScrollIntent(e) {
  const t = e && e.target
  const tag = t && t.tagName ? t.tagName.toLowerCase() : ''
  if (tag === 'input' || tag === 'textarea' || (t && t.isContentEditable)) return // 输入框内的按键/滚动不算
  lastUserScrollAt = Date.now()  // 先记「用户主动滚动」意图（onScroll 据此判断，非上滑也要记）
  let up = false
  if (e.type === 'keydown') {
    up = e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === 'Home'
  } else if (e.type === 'touchmove') {
    const y = e.touches && e.touches[0] ? e.touches[0].clientY : null
    up = y != null && lastTouchY != null && y > lastTouchY  // 手指下移 = 内容上滑
    if (y != null) lastTouchY = y
  } else { // wheel
    up = e.deltaY < 0
  }
  // 上滑离开底部 → 立即暂停跟随并停泵（停泵后不再有每帧写底，用户滚动立刻生效）
  if (up && followLatest.value) { followLatest.value = false; stopFollowPump() }
}
// 解析「当前真实可见」的思考流滚动容器。模板 ref 在 .think-list 被 Vue 重建后会指向
// 脱离 DOM 的幽灵节点，故优先用 thinkBox.value（仍挂文档内），否则回退实时查询。
function getThinkBox() {
  const el = thinkBox.value
  if (el && document.contains(el)) return el
  return document.querySelector('.think-list')
}
// 把 onScroll 监听绑到实时 .think-list；节点被重建时自动换绑到新节点，避免监听丢失。
function bindScrollIfNeeded() {
  const box = getThinkBox()
  if (box === boundScrollBox) return
  if (boundScrollBox) boundScrollBox.removeEventListener('scroll', onScroll)
  boundScrollBox = box
  if (box) box.addEventListener('scroll', onScroll)
}
function doScrollToBottom() {
  const box = getThinkBox()
  if (!box) return
  // .think-list 即滚动容器：绝对滚到底，最新一条贴着输入栏上沿。
  box.scrollTop = box.scrollHeight
}
function followPump() {
  if (!followLatest.value) { followPumpId = 0; lastPumpTop = -1; return }
  // 永远重新调度；try/catch 防止单次异常导致泵"死掉"后 followPumpId 残留非零、
  // ensureFollowPump 误判仍在运行而永不再启动（这正是之前外层持续滞后 ~200px 的根因）。
  try {
    const box = getThinkBox()
    if (box) {
      // 用户把列表拖离底部 → 立即停泵让位（滚轮/触摸/按键已由 onUserScrollIntent 直接判定；
      // 这里兜住「拖滚动条」这类不触发任何意图事件的路径）——修复「生成中/展开思考流后被
      // 钉在底部、无法上翻查看被遮挡消息」。只认 scrollTop 相对泵上次写入位置的"回退"，
      // 内容增长（scrollTop 不变、scrollHeight 变大）不会误判成用户滚动。
      if (lastPumpTop >= 0 && box.scrollTop < lastPumpTop - 2) {
        followLatest.value = false
        followPumpId = 0
        lastPumpTop = -1
        return
      }
      box.scrollTop = box.scrollHeight
      lastPumpTop = box.scrollTop
    }
  } catch (e) {}
  followPumpId = requestAnimationFrame(followPump)
}
// 确保跟随泵在运行（幂等）。流式期间每帧把外层钉在底部，彻底消除滞后。
function ensureFollowPump() {
  if (followLatest.value && !followPumpId && typeof requestAnimationFrame === 'function') {
    lastPumpTop = -1
    followPumpId = requestAnimationFrame(followPump)
  }
}
// 流式内容（新增记录 / 逐字 delta）出现时把思考流钉到底部。
// 【稳健修复】MutationObserver 绑定到稳定的父容器 .wb-center（它永不被 Vue 重建），
// 用 subtree 监听其内部任意变更——即使 .think-list 节点被重建，父容器节点不变，MO 仍能
// 触发，回调内再解析实时 .think-list 并滚到底（彻底解决"幽灵节点不滚动"导致的外层滞后）。
function attachFollowObserver() {
  if (thinkMO) { thinkMO.disconnect(); thinkMO = null }
  const center = document.querySelector('.wb-center')
  if (!center || typeof MutationObserver === 'undefined') { moTarget = null; return }
  moTarget = center
  thinkMO = new MutationObserver(() => {
    if (followLatest.value) { bindScrollIfNeeded(); doScrollToBottom() }
  })
  thinkMO.observe(center, { childList: true, subtree: true, characterData: true })
}
function stopFollowPump() {
  if (followPumpId) { cancelAnimationFrame(followPumpId); followPumpId = 0 }
  lastPumpTop = -1
}
function scrollLatest(smooth = false) {
  if (smooth) {
    const box = getThinkBox()
    if (box) box.scrollTo({ top: box.scrollHeight, behavior: 'smooth' })
  } else {
    doScrollToBottom()
  }
  // 只有创作真正进行中才启动 rAF 跟随泵，避免生成结束后仍锁定滚动。
  if (running.value && followLatest.value) ensureFollowPump()
}
function focusRecord(n) {
  if (!n.node_id) return
  const rec = records.value.find((r) => r.node_id === n.node_id)
  if (rec) {
    expanded.value = rec.record_id
    // 同 jumpToPrompt：先停自动跟随，否则运行中跳转被 rAF 泵每帧拉回底部
    followLatest.value = false
    stopFollowPump()
    nextTick(() => scrollRecToCenter(rec.record_id))
  }
}
// 点节点：展开/收起内联快照（对标 n8n 节点内执行数据预览）+ 联动右侧思考流
// 点节点主体 = 联动跳到对应思考流记录（手册要求的双向联动，不是折叠动作）
function onNodeClick(n) {
  focusRecord(n)
}
// 节点详情的展开/折叠 = 只认节点上的 › 按钮，避免点内容时误折叠
function toggleNodeDetail(n) {
  expandedNode.value = expandedNode.value === n.node_id ? null : n.node_id
}
// 思考流记录的展开/折叠（同理，只认 › 按钮）
function toggleRecord(rid) {
  const willExpand = expanded.value !== rid
  expanded.value = willExpand ? rid : null
  const rec = records.value.find((r) => r.record_id === rid)
  if (willExpand) {
    // 用户手动展开：标记 userPinned，流结束的延迟自动收起不会收它（OSS 用户意图优先）
    userPinned.value = rid
    // 若该记录当前正流式且曾被折叠 → 解除折叠覆盖（用户重新展开）
    if (rec && isLiveRec(rec)) manualCollapsedLive.value = null
    // 展开后内容变高：若仍处于「跟随最新」，把展开内容底部顶进窗口
    if (followLatest.value) nextTick(() => { autoScrollLive(rid); scrollLatest() })
  } else {
    // 用户主动折叠：若正流式 → 记下，避免 watch(liveRids) 在下一 delta 重展开（修复「点折叠无效」）
    if (rec && isLiveRec(rec)) manualCollapsedLive.value = rid
    // 用户折叠了自己手动展开的某条 → 解除 pin（否则延迟自动收起不会收它）
    if (userPinned.value === rid) userPinned.value = null
  }
}

// ---------------------------------------------------------------------
// 底部创作设置：模型选择 / 流式传输 / 角色卡片 / 测试对话
// 模型与密钥仍来自「设置 → 在线 LLM」，这里只做选择与连通性验证
// ---------------------------------------------------------------------
const LS_MODEL = 'wn_creative_chat_model'
const LS_STREAM = 'wn_creative_streaming'

const chatModel = ref(localStorage.getItem(LS_MODEL) || '')
const streaming = ref(localStorage.getItem(LS_STREAM) !== '0') // 默认开启
// 创作设置弹窗（模型下拉已提到顶部工具栏，弹窗只放流式/角色/测试对话）
const setupOpen = ref(false)
const modelOptions = ref([])
const modelsLoading = ref(false)
const modelsNote = ref('')
const currentModel = ref('') // 设置页已配置模型（实际生成所用）

watch(chatModel, (v) => {
  localStorage.setItem(LS_MODEL, v || '')
  if (v) recordRecentModel(v)   // 选中即计入「最近使用」
})
watch(streaming, (v) => localStorage.setItem(LS_STREAM, v ? '1' : '0'))

// ---- 最近使用模型（复用 ProjectModelBar 的「最近 + 全部」分组范式）----
const LS_RECENT = 'wn_creative_recent_models'
const recentModels = ref(JSON.parse(localStorage.getItem(LS_RECENT) || '[]'))
const modelUsage = ref([])
const usageMap = computed(() => {
  const m = {}
  for (const u of modelUsage.value) m[u.model] = u
  return m
})
const restModels = computed(() => modelOptions.value.filter((m) => !recentModels.value.includes(m)))

function recordRecentModel(m) {
  if (!m) return
  const next = [m, ...recentModels.value.filter((x) => x !== m)].slice(0, 6)
  recentModels.value = next
  localStorage.setItem(LS_RECENT, JSON.stringify(next))
}
// token 消耗格式化：百万用 M，千用 k（用户要求 M 单位）
function fmtTokens(n) {
  n = Number(n) || 0
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M'
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'k'
  return String(n)
}
async function loadUsage() {
  try {
    const r = await API.creativeModelUsage()
    modelUsage.value = (r && r.items) || []
  } catch {
    modelUsage.value = []
  }
}

async function loadModels() {
  modelsLoading.value = true
  modelsNote.value = ''
  try {
    const r = await API.creativeModels()
    const list = (r && r.models) || []
    const current = (r && r.current) || ''
    modelOptions.value = list
    modelsNote.value = (r && r.note) || (list.length ? '' : '未获取到模型')
    // 默认选中「设置里已配置的模型」：平台列表里很多是可见但未开通的
    // （典型：doubao-lite-* 对该 key 直接 404），选第一个会让测试对话一上手就失败。
    if (list.length) {
      // current 不在列表里也保留为选项，方便直接使用已配置的模型
      if (current && !list.includes(current)) list.unshift(current)
      currentModel.value = current
      // 实际生成用设置页模型：把它计入「最近使用」，确保配置模型始终置顶分组
      if (current) recordRecentModel(current)
      // 默认选中：优先「最近使用过的模型」，其次设置页模型，最后列表首项
      // —— 满足「最近使用的模型放在首位」
      if (!chatModel.value) chatModel.value = recentModels.value[0] || current || list[0]
      else if (!list.includes(chatModel.value)) {
        modelsNote.value = '当前选择的模型不在列表中，仍可继续使用（建议用测试对话验证）'
      }
    }
  } catch (e) {
    modelsNote.value = '获取模型列表失败：' + (e?.message || e)
  } finally {
    modelsLoading.value = false
  }
}

// ---- 角色系统（M1：多角色库 + 分屏编辑器，接 /creative/roles）----
const roles = ref([])
const roleState = usePersistedState('wn_creative_active_role', { id: '' })
const activeRoleId = computed({
  get: () => roleState.id || '',
  set: (v) => { roleState.id = v || '' },
})

// 技能注册表 + 当前角色已选技能（M2：Skills 体系）
const skillsRegistry = ref([])
const currentSkills = computed(() => {
  const role = roles.value.find((r) => r.role_id === activeRoleId.value)
  const ids = (role && role.skills_json) || []
  return ids
    .map((id) => skillsRegistry.value.find((s) => s.skill_id === id))
    .filter(Boolean)
})
async function loadSkills() {
  try {
    const r = await API.creativeSkillsList()
    skillsRegistry.value = (r.items || []).slice()
  } catch (e) {
    confirm.alertError({ title: '加载技能列表失败', message: String(e?.message || e) })
  }
}

// MCP 服务注册表 + 当前角色已绑定（M3：切角色 → MCP 动态变化）
const mcpRegistry = ref([])
const currentMcp = computed(() => {
  const role = roles.value.find((r) => r.role_id === activeRoleId.value)
  const ids = (role && role.mcp_json) || []
  return ids
    .map((id) => mcpRegistry.value.find((m) => m.server_id === id))
    .filter(Boolean)
})
async function loadMcp() {
  try {
    const r = await API.creativeMcpList()
    mcpRegistry.value = (r.items || []).slice()
  } catch (e) {
    confirm.alertError({ title: '加载 MCP 服务失败', message: String(e?.message || e) })
  }
}

// ---- 底部输入框「＋」技能展开器（2026-09-21 用户要求：技能从顶部栏下沉到对话输入框）----
// 顶部栏原来直接平铺技能 / 连接器 chips，条目多时把标题、模型下拉都挤走了；
// 现在统一收进输入框左下角的「＋」，点击展开查看「已有技能」（仍来自当前角色，只读展示）。
const skillsOpen = ref(false)
const activeRoleName = computed(() => {
  const r = roles.value.find((x) => x.role_id === activeRoleId.value)
  if (!r) return '未选角色'
  return (r.avatar ? r.avatar + ' ' : '') + r.name
})
const capCount = computed(() => currentSkills.value.length + currentMcp.value.length)
const prevRoleId = ref('')
const roleEditorOpen = ref(false)
const roleEditorId = ref('')
const roleScopeLabel = { image: '画面企划', script: '剧本创作', plan: '企划/分镜', custom: '自定义' }

// ---- Phase 4：技能市场抽屉（本地技能库市场，对标自由画布技能社区）----
// 约束：远程 plaza 后端在 official_canvas/（对 AI 只读），无法扩展；
// 故落地为基于 /creative/skills 本地端点的「本地技能库市场」：浏览 + 一键本会话激活 + 运行态徽标。
const marketOpen = ref(false)
const marketSkills = ref([])
const marketLoading = ref(false)
const activatedSkills = computed(() => {
  const a = current.value?.activated_skills
  if (Array.isArray(a)) return a
  if (typeof a === 'string') { try { return JSON.parse(a) || [] } catch { return [] } }
  return []
})
const activeRoleScope = computed(() => {
  const r = roles.value.find((x) => x.role_id === activeRoleId.value)
  return r?.scope || ''
})
function skillScopeArr(sk) {
  const ssc = sk.scopes || sk.scopes_json || []
  if (Array.isArray(ssc)) return ssc
  if (typeof ssc === 'string') { try { return JSON.parse(ssc || '[]') } catch { return [] } }
  return []
}
function scopeMatch(sk) {
  const sc = activeRoleScope.value
  if (!sc) return true
  const arr = skillScopeArr(sk)
  return !arr.length || arr.includes(sc)
}
async function openMarket() {
  marketOpen.value = true
  marketLoading.value = true
  try {
    const r = await API.creativeSkillsList()
    skillsRegistry.value = (r.items || []).slice()
    marketSkills.value = skillsRegistry.value
  } catch (e) {
    confirm.alertError({ title: '加载技能市场失败', message: String(e?.message || e) })
  } finally {
    marketLoading.value = false
  }
}
async function toggleMarketSkill(sk) {
  const active = !activatedSkills.value.includes(sk.skill_id)
  try {
    const r = await API.creativeSessionActivateSkill(currentSid.value, { skill_id: sk.skill_id, active })
    if (r && r.activated_skills) {
      if (current.value) current.value.activated_skills = r.activated_skills
    }
  } catch (e) {
    confirm.alertError({ title: '激活技能失败', message: String(e?.message || e) })
  }
}
// 已激活技能名（对话流徽标用）
const activatedSkillNames = computed(() => activatedSkills.value.map((sid) => {
  const sk = skillsRegistry.value.find((s) => s.skill_id === sid)
  return sk ? sk.name : sid
}))

async function loadRoles() {
  try {
    const r = await API.creativeRolesList()
    roles.value = (r.items || []).slice()
    // 恢复当前角色：若持久化的不在列表，回退到第一个（内置）
    const ids = roles.value.map((x) => x.role_id)
    if (activeRoleId.value && !ids.includes(activeRoleId.value)) {
      activeRoleId.value = ids[0] || ''
    } else if (!activeRoleId.value && ids.length) {
      activeRoleId.value = ids[0]
    }
    prevRoleId.value = activeRoleId.value
  } catch (e) {
    confirm.alertError({ title: '加载角色列表失败', message: String(e?.message || e) })
  }
}

function onRoleChange(v) {
  // 预设锁定兜底（el-select 已 disabled，正常点不到；防程序化/键盘改值绕过）
  if (presetLocked.value) {
    activeRoleId.value = prevRoleId.value
    return
  }
  if (v === '__new__') {
    roleEditorId.value = ''
    roleEditorOpen.value = true
    activeRoleId.value = prevRoleId.value // 恢复选择，避免停在「新建」
    return
  }
  prevRoleId.value = v
}

function openRoleEditor() {
  roleEditorId.value = activeRoleId.value || ''
  roleEditorOpen.value = true
}
function openRoleEditorFromSetup() {
  setupOpen.value = false
  openRoleEditor()
}
function openTestFromSetup() {
  setupOpen.value = false
  testOpen.value = true
}

async function onRoleSaved(role) {
  await loadRoles()
  if (role && role.role_id) activeRoleId.value = role.role_id
  roleEditorOpen.value = false
}
async function onRoleDeleted() {
  await loadRoles()
  const ids = roles.value.map((x) => x.role_id)
  if (!ids.includes(activeRoleId.value)) activeRoleId.value = ids[0] || ''
  roleEditorOpen.value = false
}

// ---- 测试对话窗口（验证模型是否可用）----
const testOpen = ref(false)
const testMsg = ref('你好，请用一句话介绍你自己')
const testRunning = ref(false)
const testResult = ref(null)

async function runTestChat() {
  testRunning.value = true
  testResult.value = null
  const t0 = Date.now()
  try {
    const r = await API.creativeTestChat({
      message: testMsg.value,
      model: chatModel.value,
      stream: streaming.value,
    })
    testResult.value = { ...(r || {}), wall_ms: Date.now() - t0 }
  } catch (e) {
    testResult.value = { ok: false, error: String(e?.message || e), wall_ms: Date.now() - t0 }
  } finally {
    testRunning.value = false
  }
}
function copyNodePrompt(n) {
  const snap = n.content_snapshot || {}
  const scope = snap.scope || 'image'
  const text = scope === 'image' ? (snap.prompt_en || '') : JSON.stringify(snap, null, 2)
  if (!text) return
  navigator.clipboard?.writeText(text).then(
    () => confirm.ok({ title: '已复制', message: scope === 'image' ? '英文提示词已复制到剪贴板' : '内容已复制到剪贴板' }),
    () => {},
  )
}

// ---- 会话操作 ----
async function newSession() {
  try {
    const r = await API.creativeSessionCreate({ title: '未命名创作', mode: mode.value })
    const s = r.session
    currentSid.value = s.session_id
    current.value = s
    titleDraft.value = s.title
    text.value = ''
    activeVariant.value = 0
    activeRound.value = 1
    refineText.value = ''
    libOpen.value = false
    // 【修复】新会话是「草稿」态，必须把上一会话遗留的运行标记清掉
    // （running 由 loadSession 按 status 赋值，此处 set 过 current 却不复位 → 新会话仍显示
    //  「生成中/停止」、模式下拉与顶部预设继续被锁，实测 2026-09-17 复现）
    running.value = false
    runningSince.value = 0
    lastActivityAt.value = 0
    await refreshSessions()
    bindWs()
  } catch (e) {
    confirm.alertError({ title: '新建会话失败', message: e.message || String(e) })
  }
}
async function openSession(sid) {
  libOpen.value = false
  await loadSession(sid, true)
}
async function directorReview() {
  if (!current.value || running.value) return
  try {
    const r = await API.creativeDirectorReview(current.value.session_id)
    await loadSession(current.value.session_id, false)
    if (r.verdict === '通过') {
      confirm.ok({ title: '导演审查通过', message: '无明显问题，可进入出图' })
    } else {
      confirm.ok({ title: '导演审查：' + r.verdict, message: (r.issues || []).join('；') })
    }
  } catch (e) {
    confirm.alertError({ title: '导演审查失败', message: e.message || String(e) })
  }
}

async function loadSession(sid, bind) {
  try {
    const r = await API.creativeSessionGet(sid)
    currentSid.value = sid
    // 轮询兜底（bind=false）时保留正在流式记录的本地累积值，防止覆盖 WS 实时推送
    // （流式进行中后端未写库，DB 快照 full_text 为空）。首次加载/切换会话用全量覆盖。
    current.value = bind
      ? r.session
      : { ...r.session, records: mergeRecords(current.value?.records, r.session.records) }
    titleDraft.value = r.session.title
    mode.value = r.session.mode || '主题'
    // 会话级预设回填：打开历史会话时，顶部锁定的角色/技能 chips 必须是这次创作**真正用的角色**
    // （后端按会话行 role_id 拼 prompt），否则「锁定的东西」展示出来是假的。
    if (bind && r.session.role_id) activeRoleId.value = r.session.role_id
    const inp = r.session.input || {}
    text.value = inp.text || ''
    activeVariant.value = 0
    refineText.value = ''
    activeRound.value = roundList.value.slice(-1)[0] || 1
    // 【2026-09-21 修复·用户报「生成中思考流滚动不了、看不到前面的信息」】
    // 原实现无条件 `followLatest = running && scrollLatest()`，而本函数会被 3s 轮询兜底
    // 反复调用 → ① 用户上滑暂停跟随的意图每 3s 被改回 true（跟随被强行重启）；
    // ② 每 3s 无条件滚到底，把用户正在阅读的历史位置顶走。二者叠加 = 生成中永远读不到历史。
    // 修法：只在「首次打开/切换会话(bind)」或「状态刚进入进行中」时回到最新并重置跟随；
    // 轮询兜底（bind=false 且状态未变）只刷新数据，**绝不触碰滚动位置与跟随开关**。
    const wasRunning = running.value
    running.value = r.session.status === '进行中'
    const enteredRunning = running.value && !wasRunning
    if (bind || enteredRunning) {
      // 仅在创作进行中才自动跟随，避免已结束会话锁定滚动。
      followLatest.value = running.value
      nextTick(() => scrollLatest())
    }
    if (bind) bindWs()
    loadCtxGauge() // 打开/切换会话：刷新顶栏上下文用量徽标
    // 断线重连拉全量：保证刷新不丢（手册 0.6）
  } catch (e) {
    confirm.alertError({ title: '打开会话失败', message: e.message || String(e) })
  }
}
function bindWs() {
  if (wsUnsub) { wsUnsub(); wsUnsub = null }
  if (!currentSid.value) return
  wsUnsub = ws.subscribe('creative:' + currentSid.value, onWs)
}
async function start() {
  // 【修复·2026-09-28】首次创作（`currentSid` 为空）会先走 newSession()，而 newSession() 里
  // 有 `text.value = ''`（切到新会话要清掉上一会话的主题）→ 用户刚输入的创作主题被清空 →
  // 紧随其后的 canStart 校验必然失败 → 创作根本没启动，只弹一个「请先输入创作主题」（实测：
  // 点「确认创作」后无任何 /session/start 请求）。处理：先用用户实际输入校验，建会话后写回。
  const typed = (text.value || '').trim()
  if (!typed && mode.value !== '自由') {
    confirm.alertError({ title: '请输入主题', message: '请先输入创作主题，或切换为「自由」模式' })
    return
  }
  if (!currentSid.value) {
    // 建会话含一次后端往返（实测 2~3s），这段同样属于「用户已发起创作」的区间：
    // running 前置，保证点击后立刻有「思考中…」反馈，不再多出一段无响应空白期。
    running.value = true
    runningSince.value = Date.now()
    lastActivityAt.value = Date.now()
    await newSession()
    // newSession() 清空输入框是为了切会话；这里是要开新会话**发这一轮**，主题必须保留
    if (typed && (text.value || '').trim() !== typed) text.value = typed
  }
  if (!canStart.value) {
    // 走到这里一定已经把 running 前置置过（或本来就是 running），必须复位，否则界面会卡在「思考中」
    running.value = false
    runningSince.value = 0
    confirm.alertError({ title: '请输入主题', message: '请先输入创作主题，或切换为「自由」模式' })
    return
  }
  running.value = true
  runningSince.value = Date.now()
  lastActivityAt.value = Date.now()
  refineTimedOut.value = false
  followLatest.value = true   // 新一轮创作：重新跟随最新
  try {
    // 生成实际使用的模型计入「最近使用」，确保下拉把常用模型置顶
    recordRecentModel(chatModel.value || currentModel.value)
    await API.creativeSessionStart(currentSid.value, { mode: mode.value, text: text.value, role_id: activeRoleId.value || '', stream: !!streaming.value, model: chatModel.value || currentModel.value || '' })
    startPolling() // 后台线程跑，进度经 WS 推送；轮询兜底防 WS 黑洞
  } catch (e) {
    running.value = false
    stopPolling()
    followLatest.value = false
    stopFollowPump()
    confirm.alertError({ title: '启动失败', message: e.message || String(e) })
  }
}
// ---- 创作确认弹窗（对标自由画布 aichat confirm 卡）----
// 首次启动（会话仍为草稿）时弹确认卡，确认后才真正调 /start；追问轮不弹。
const confirmOpen = ref(false)
function openConfirm() {
  if (!canStart.value) {
    confirm.alertError({ title: '请输入主题', message: '请先输入创作主题，或切换为「自由」模式' })
    return
  }
  confirmOpen.value = true
}
async function confirmStart() {
  confirmOpen.value = false
  await start() // 复用现有 /start 逻辑，后端零改动
}
async function stop() {
  if (!currentSid.value) return
  try {
    await API.creativeSessionStop(currentSid.value)
    running.value = false
    runningSince.value = 0
    lastActivityAt.value = 0
    followLatest.value = false
    stopFollowPump()
  } catch (e) {
    confirm.alertError({ title: '停止失败', message: e.message || String(e) })
  }
}
// ---- 【技能运行时】quick_actions：模型给的下一步追问建议（官方 SSE 末事件）----
// 只从当前成品里读，没有就显示不出来（不伪造按钮）。
const quickActions = computed(() => {
  const o = output.value
  if (!o) return []
  const list = o.quick_actions || o.used_skills || []
  return Array.isArray(list)
    ? list.filter((x) => x && typeof x.label === 'string' && x.label.trim())
          .map((x) => ({ label: x.label, payload: x.payload || {} }))
    : []
})
async function runQuickAction(qa) {
  if (!currentSid.value || running.value) return
  // 【对齐官方 2026-09-28】官方派发 `Me(Se)`：`case "send_message": Ge = Se.payload?.text || Se.label`。
  const t = String((qa && qa.payload && qa.payload.text) || (qa && qa.label) || '').trim()
  if (!t) return
  if (output.value) {
    refineText.value = t
    await submitRefine(false)
  } else {
    text.value = t            // 首轮：直接填进主题输入框再发送
    await submitChat()
  }
}

// WorkBuddy 对齐 · 点赞/点踩
function thumbUp(g) { toastRef.value?.push?.(g, '已点赞 👍') }
function thumbDown(g) { toastRef.value?.push?.(g, '已点踩 👎') }

// WorkBuddy 对齐 · 复制 AI 回复
function copyAiReply(g) {
  const txt = (g.aiRecs || []).map(r => r.text || r.content || '').join('\n')
  if (!txt) return
  navigator.clipboard.writeText(txt).then(() => {
    alert('已复制到剪贴板')
  }).catch(() => {
    alert('复制失败，请手动选择复制')
  })
}

// WorkBuddy 对齐 · 重新生成本轮
async function regenRound(g) {
  if (running.value || !currentSid.value) return
  // 用本轮用户的原始追问重新发送
  const userTxt = (g.userRecs || []).map(r => r.text || '').join('\n')
  if (!userTxt) return
  refineText.value = userTxt
  await submitRefine(true)
}

// ---- 追问润色（多轮迭代）：同一会话内基于上一轮上下文再跑一轮 ----
// force=true：达轮次上限时的「仍要追问」显式覆盖（手册 §6.6 / M6）
async function submitRefine(force = false) {
  if (!currentSid.value || running.value) return
  const t = (refineText.value || '').trim()
  if (!t) {
    confirm.alertError({ title: '请输入追问内容', message: '例如：把头发改成红色 / 换成雪天' })
    return
  }
  running.value = true
  runningSince.value = Date.now()
  lastActivityAt.value = Date.now()
  refineTimedOut.value = false
  followLatest.value = true   // 新一轮追问：重新跟随最新
  try {
    recordRecentModel(chatModel.value || currentModel.value)
    await API.creativeSessionRefine(currentSid.value, {
      text: t, stream: !!streaming.value,
      model: chatModel.value || currentModel.value || '', force: !!force,
    })
    refineText.value = ''
    startPolling() // 后台线程跑，进度经 WS 推送；轮询兜底防 WS 黑洞
  } catch (e) {
    running.value = false
    stopPolling()
    followLatest.value = false
    stopFollowPump()
    confirm.alertError({ title: '追问失败', message: e.message || String(e) })
  }
}
// 底部对话输入栏：Enter 直接发送（首次=start / 有 output=追问）；
// Shift+Enter 换行；Ctrl/Cmd+Enter 亦发送（兼容旧习惯）
function onChatKeydown(e) {
  if (e.key !== 'Enter') return
  if (e.isComposing) return // 中文输入法候选确认，不当作发送
  if (e.shiftKey && !e.ctrlKey && !e.metaKey) return // Shift+Enter 交给 textarea 换行
  e.preventDefault()
  if (!output.value) start()
  else submitRefine()
}
// 会话标题编辑：改标题必须经确认（用户要求），取消则回滚输入框
async function renameSession() {
  if (!currentSid.value) return
  const next = (titleDraft.value || '').trim() || '未命名创作'
  const prev = (current.value?.title || '未命名创作')
  if (next === prev) return
  const okChange = await confirm.open({
    title: '修改会话标题',
    message: `确认把标题改为「${next}」吗？`,
    confirmText: '保存',
  })
  if (!okChange) { titleDraft.value = prev; return }
  try {
    await API.creativeSessionPatch(currentSid.value, { title: next })
    if (current.value) current.value.title = next
    await refreshSessions()
  } catch (e) {
    titleDraft.value = prev
    confirm.alertError({ title: '重命名失败', message: e.message || String(e) })
  }
}
async function refreshSessions() {
  try {
    const r = await API.creativeSessionList('', 100)
    sessions.value = r.items || []
  } catch (e) { /* noop */ }
}

// ---- 左侧词库联动（决策③：只记节点，不重跑）----
async function removeTag(t) {
  if (!currentSid.value) return
  try {
    await API.creativeSessionTagChange(currentSid.value, { added: [], removed: [t.zh || t.en] })
    confirm.ok({ title: '已记录词条变更', message: '移除「' + (t.zh || t.en) + '」仅新增一条「词条变更」节点，不触发就地重跑。可在「新创作」中带入此词条组合重新生成。' })
  } catch (e) {
    confirm.alertError({ title: '操作失败', message: e.message || String(e) })
  }
}
async function submitMissing(m) {
  try {
    const r = await API.creativeMissingSubmit({
      zh: m.zh, en: m.en || '', category: m.category || '未分类',
      reason: m.reason || '词库未收录', confidence: m.confidence || 0.8,
      session_id: currentSid.value,
    })
    confirm.ok({ title: '缺词已载入审核', message: '「' + m.zh + '」进入审核待办（来源：创作发现）。' })
  } catch (e) {
    confirm.alertError({ title: '载入失败', message: e.message || String(e) })
  }
}

// ---- 思考流：AI 自由回答的轻量渲染 ----
// 不引入 markdown 库（本格式很窄）：只把「``` 代码块」与散文分开，
// 散文用文本插值逐行加样式（小标题/字段标签/列表），全程不用 v-html，避免 XSS。
// 判定一条记录是否是「AI 的自由作答」：思考类型 + 有全文 + 全文是自然语言而非 JSON。
// （意图解析那类思考记录的 full_text 是 JSON，应保持 summary + 折叠，别展开成聊天。）
// 另外：模型思维链（整段英文长文）不是「回答」——它该折叠成一行 summary、点开才看全文，
// 否则 1.5 万字的英文 CoT 会直接铺满思考流（2026-09-17 真实事故，用户："这啥玩意"）。
function _looksLikeCot(txt) {
  const s = String(txt || '')
  if (s.length < 400) return false
  const cjk = (s.match(/[\u4e00-\u9fa5]/g) || []).length
  const latin = (s.match(/[A-Za-z]/g) || []).length
  return cjk / s.length < 0.05 && latin > s.length * 0.15
}
function isAnswerRec(r) {
  if (!r || r.type !== '思考' || !r.full_text) return false
  if (r.summary === '生成中…') return false
  const t = String(r.full_text).trimStart()
  if (t.startsWith('{') || t.startsWith('[')) return false
  if (_looksLikeCot(r.full_text)) return false
  return true
}
// 把自由回答切成「散文段 / 代码块段」；代码块 = 可直接出图的提示词 或 结构化数据(json)
// 【2026-09-17】区分两类代码块：json = 给下游的结构化中间数据（聊天流里折叠），
// 其余（英文提示词等）= 用户要看的成品（照常显示 + 一键复制）。
function _isJsonSeg(lang, body) {
  const b = String(body || '').trim()
  if (lang && /json/i.test(lang)) return true
  return b.startsWith('{') || b.startsWith('[')
}
// 兜底：模型偶尔不套 ``` 围栏，直接把 JSON 贴在回答里 —— 也要识别出来并折叠。
function splitBareJson(text) {
  const s = String(text || '')
  const i = s.search(/[{[]/)
  if (i < 0) return [{ code: false, text: s }]
  const open = s[i]
  const close = open === '{' ? '}' : ']'
  let depth = 0
  let inStr = false
  let esc = false
  let end = -1
  for (let k = i; k < s.length; k++) {
    const ch = s[k]
    if (inStr) {
      if (esc) esc = false
      else if (ch === '\\') esc = true
      else if (ch === '"') inStr = false
      continue
    }
    if (ch === '"') inStr = true
    else if (ch === open) depth++
    else if (ch === close) { depth--; if (depth === 0) { end = k; break } }
  }
  if (end < 0) return [{ code: false, text: s }]
  const body = s.slice(i, end + 1)
  let looksJson = false
  try { JSON.parse(body); looksJson = true } catch (_) { looksJson = /"[\w\u4e00-\u9fa5_]+"\s*:/.test(body) }
  if (!looksJson) return [{ code: false, text: s }]
  const segs = []
  if (s.slice(0, i).trim()) segs.push({ code: false, text: s.slice(0, i) })
  segs.push({ code: true, json: true, lang: 'json', text: body })
  if (s.slice(end + 1).trim()) segs.push({ code: false, text: s.slice(end + 1) })
  return segs
}
function mdSegments(text) {
  const t = String(text || '')
  const out = []
  const re = /```([^\n]*)\n?([\s\S]*?)```/g
  let last = 0
  let m
  while ((m = re.exec(t))) {
    if (m.index > last) out.push(...splitBareJson(t.slice(last, m.index)))
    const lang = (m[1] || '').trim()
    const body = (m[2] || '').replace(/\n+$/, '')
    out.push({ code: true, json: _isJsonSeg(lang, body), lang: lang || 'text', text: body })
    last = re.lastIndex
  }
  if (last < t.length) out.push(...splitBareJson(t.slice(last)))
  return out.filter((s) => s.code || s.text.trim())
}
// 结构化数据默认折叠（已由成品卡整理），点开才看原文
const openJson = reactive({})
function isJsonOpen(k) { return !!openJson[k] }
function toggleJson(k) { openJson[k] = !openJson[k] }
// 散文段逐行标注：小标题（①/一、/数字. /###）、字段标签（英文提示词 等）、列表、空行
const MD_H_RE = /^\s*(?:[①-⑳]|[一二三四五六七八九十]+[、.]|#{1,4}\s|\d+\s*[、.]\s)/
const MD_LABEL_RE = /^\s*(?:英文提示词|中文对照|中文翻译|负向提示词|负面提示词|使用建议|参数说明|画面提示词)\s*[:：]?/
const MD_LI_RE = /^\s*(?:[-*·]|\d+[)）])\s+/
function proseLines(text) {
  return String(text || '').split('\n').map((raw) => {
    const line = raw.replace(/\s+$/, '').replace(/\*\*/g, '')
    return {
      text: line,
      h: MD_H_RE.test(line),
      label: MD_LABEL_RE.test(line),
      li: MD_LI_RE.test(line),
      gap: !line.trim(),
    }
  })
}
// 复制任意文本（代码块提示词一键复制）
function copyText(text) {
  const t = String(text || '')
  if (!t) return
  navigator.clipboard?.writeText(t).then(
    () => confirm.ok({ title: '已复制', message: '提示词已复制到剪贴板' }),
    () => confirm.alertError({ title: '复制失败', message: '浏览器未授予剪贴板权限，请手动选中复制' }),
  )
}

// ---- 成品区操作 ----
function copyEn() {
  if (isImage.value) {
    const en = variantList.value[activeVariant.value]?.en || ''
    if (!en) return
    navigator.clipboard?.writeText(en).then(
      () => confirm.ok({ title: '已复制', message: '英文提示词已复制到剪贴板' }),
      () => {},
    )
  } else {
    const o = output.value
    if (!o) return
    navigator.clipboard?.writeText(JSON.stringify(o, null, 2)).then(
      () => confirm.ok({ title: '已复制', message: '内容已复制到剪贴板' }),
      () => {},
    )
  }
}
function downloadJson() {
  const o = output.value
  if (!o) return
  const blob = new Blob([JSON.stringify(o, null, 2)], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = (titleDraft.value || 'prompt') + '.json'
  a.click()
  URL.revokeObjectURL(a.href)
}
// 下载成品文件实体（从后端磁盘取回，证明"生成结果存为文件"，区别于内存态 downloadJson）
// ---- 成品 Markdown 查看器（2026-09-28：JSON 不直观 → 落 MD 人读 + 浮层侧边栏查看）----
// 侧边栏为 position:fixed 浮层（像弹窗），展开不影响页面原有长宽高。
const mdViewerOpen = ref(false)
const mdViewerLoading = ref(false)
const mdViewerText = ref('')
const mdViewerOid = ref('')
// ---- 侧边栏宽度（2026-09-28：⇔ 预设 + 左缘拖拽，上限 = 视口半屏）----
// mdvWidth=0 表示未自定义 → 走 CSS 默认宽度；拖拽/⇔ 后写入具体 px 并持久化。
const MDV_MIN_W = 320
const MDV_LS_KEY = 'mdv_drawer_width'
const mdvWidth = ref(0)
const mdvDragging = ref(false)
function mdvClamp(w) {
  const max = Math.max(MDV_MIN_W, Math.floor(window.innerWidth * 0.5))  // 全局半屏上限
  return Math.round(Math.min(Math.max(w, MDV_MIN_W), max))
}
function mdvPersist() {
  try { localStorage.setItem(MDV_LS_KEY, String(mdvWidth.value)) } catch (e) { /* 存储不可用则仅本次生效 */ }
}
function mdvToggleWide() {
  mdvWidth.value = mdvWidth.value > 640 ? 520 : mdvClamp(940)
  mdvPersist()
}
function mdvResizeStart(e) {
  const drawer = e.target.closest('.mdv-drawer')
  if (!drawer) return
  const startX = e.clientX
  const startW = drawer.getBoundingClientRect().width
  mdvDragging.value = true
  const onMove = (ev) => {
    mdvWidth.value = mdvClamp(startW + (startX - ev.clientX))   // 左缘手柄：向左拖 = 变宽
  }
  const onUp = () => {
    mdvDragging.value = false
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onUp)
    mdvPersist()
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
  window.addEventListener('pointercancel', onUp)
}
// 初始化：恢复上次拖拽宽度；窗口缩放时把当前宽度钳回半屏内
try {
  const saved = Number(localStorage.getItem(MDV_LS_KEY))
  if (Number.isFinite(saved) && saved > 0) mdvWidth.value = saved
} catch (e) { /* ignore */ }
onMounted(() => {
  window.addEventListener('resize', onMdvWindowResize)
  if (mdvWidth.value) mdvWidth.value = mdvClamp(mdvWidth.value)
})
function onMdvWindowResize() {
  if (mdvWidth.value) mdvWidth.value = mdvClamp(mdvWidth.value)
}
// 【2026-09-28】支持按指定 oid 打开（消息下方的「文件落地位置说明 · 📖 查看」按钮，
// 打开的是**那条消息所在轮次**的成品，而不是当前成品；不传则沿用当前成品，行为不变）。
async function openMdViewer(oid) {
  const o = oid ? { file_entity_id: String(oid) } : output.value
  if (!o || !o.file_entity_id) return
  mdViewerOid.value = o.file_entity_id
  mdViewerOpen.value = true
  mdViewerLoading.value = true
  mdViewerText.value = ''
  try {
    mdViewerText.value = await API.creativeSessionOutputMarkdown(currentSid.value, o.file_entity_id)
  } catch (e) {
    confirm.alertError({ title: '读取 Markdown 失败', message: e.message || String(e) })
    mdViewerOpen.value = false
  } finally {
    mdViewerLoading.value = false
  }
}
// 极简 Markdown → 安全块（全程文本插值，不用 v-html）：h1-h3 / 列表 / 引用 / 代码块 / 分隔线 / 段落
function mdToBlocks(text) {
  const lines = String(text || '').replace(/\r\n/g, '\n').split('\n')
  const blocks = []
  let inFence = false
  let buf = []
  const flushPara = () => {
    if (buf.length) { blocks.push({ t: 'p', text: buf.join('\n') }); buf = [] }
  }
  for (const ln of lines) {
    const fence = /^```(\w*)\s*$/.exec(ln)
    if (fence) {
      if (!inFence) {
        flushPara()
        inFence = true
        blocks.push({ t: 'code', lang: fence[1] || 'text', text: '' })
      } else {
        inFence = false
      }
      continue
    }
    if (inFence) {
      const b = blocks[blocks.length - 1]
      b.text += (b.text ? '\n' : '') + ln
      continue
    }
    const h = /^(#{1,3})\s+(.*)$/.exec(ln)
    if (h) { flushPara(); blocks.push({ t: 'h' + h[1].length, text: h[2] }); continue }
    if (/^-{3,}$/.test(ln.trim())) { flushPara(); blocks.push({ t: 'hr', text: '' }); continue }
    const li = /^[-*]\s+(.*)$/.exec(ln)
    if (li) { flushPara(); blocks.push({ t: 'li', text: li[1] }); continue }
    const q = /^>\s?(.*)$/.exec(ln)
    if (q) { flushPara(); blocks.push({ t: 'quote', text: q[1] }); continue }
    if (!ln.trim()) { flushPara(); continue }
    buf.push(ln)
  }
  flushPara()
  return blocks
}
// **粗体** 内联拆分（返回片段数组，模板里 <b> 插值渲染，天然 XSS 安全）
function mdInline(s) {
  const parts = []
  String(s || '').split('**').forEach((seg, i) => { if (seg) parts.push({ b: i % 2 === 1, t: seg }) })
  return parts.length ? parts : [{ b: false, t: '' }]
}
const mdViewerBlocks = computed(() => mdToBlocks(mdViewerText.value))
async function downloadMdFile() {
  const o = output.value
  if (!o || !o.file_entity_id) return
  try {
    const text = await API.creativeSessionOutputMarkdown(currentSid.value, o.file_entity_id)
    const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = o.file_entity_id + '.md'
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) {
    confirm.alertError({ title: '下载 Markdown 失败', message: e.message || String(e) })
  }
}
async function copyMdFile() {
  try {
    const text = mdViewerText.value ||
      await API.creativeSessionOutputMarkdown(currentSid.value, mdViewerOid.value)
    copyText(text)
  } catch (e) {
    confirm.alertError({ title: '复制失败', message: e.message || String(e) })
  }
}
// Esc 关闭：挂在 window 上（div 上的 @keydown 需要先获得焦点，历史会话里不可靠）
function onMdViewerKeydown(e) {
  if (e.key === 'Escape') { e.stopPropagation(); mdViewerOpen.value = false }
}
watch(mdViewerOpen, (open) => {
  if (open) window.addEventListener('keydown', onMdViewerKeydown, true)
  else window.removeEventListener('keydown', onMdViewerKeydown, true)
})
// 送文生图：复制正/负面提示词 → 跳转「本地文生图」页并自动填入（2026-09-10 改）
// 旧实现是「存一条空 output 到会话历史」+ 一句"后续接入"，用户点完无实际动作，改为真实闭环。
async function sendToT2i() {
  if (!output.value) return
  const v = variantList.value[activeVariant.value] || {}
  const prompt = (v.en || v.zh || output.value.prompt_en || output.value.prompt_zh || '').trim()
  const negative = (v.negative || output.value.negative || '').trim()
  if (!prompt && !negative) {
    confirm.alertError({ title: '无法送文生图', message: '当前画面卡没有可用的提示词（正/负面均为空）。' })
    return
  }
  // ① 复制到剪贴板（正 + 负）
  try {
    const text = negative ? `${prompt}\n\n负面提示词：${negative}` : prompt
    await navigator.clipboard?.writeText(text)
  } catch (e) { /* 剪贴板不可用不阻断跳转 */ }
  // ② 登记意图并跳转本地文生图（由 Txt2Img 页面消费填入 state.prompt/negative）
  setPendingPromptT2i({ prompt, negative, from: 'creative' })
  router.push('/txt2img')
  confirm.ok({
    title: '已发送到文生图',
    message: '正/负面提示词已复制到剪贴板，并已填入「本地文生图」页面，可直接点生成。',
  })
}
async function collectInspiration() {
  // 收藏到灵感（M4-1 落库 inspiration_collection，可在「灵感收藏」页带词条来源落入项目）
  if (!currentSid.value || !output.value) return
  const o = output.value || {}
  const sc = o.scope || 'image'
  const itemType = sc === 'image' ? '成品' : '剧情卡'
  const content = { ...o }
  if (sc !== 'image' && !content.title) content.title = o.logline || '（无标题）'
  try {
    await API.creativeCollectionCreate({
      session_id: currentSid.value,
      item_type: itemType,
      content,
      origin_tags: usedTags.value,
    })
    confirm.ok({ title: '已收藏', message: `已存入灵感收藏（${itemType}），可在「灵感收藏」页带词条来源落入项目。` })
  } catch (e) {
    confirm.alertError({ title: '收藏失败', message: e.message || String(e) })
  }
}

// ---- 存为配方（M3-8b / 手册 2.2④：把用到的词条组合存成「我的配方」）----
// 走内联命名（本项目禁止原生 window.prompt），保存后落库 user_recipes
const recipeNaming = ref(false)
const recipeNameDraft = ref('')
function beginSaveRecipe() {
  if (!output.value) return
  recipeNameDraft.value = (current.value?.title || '配方') + ' ' + new Date().toLocaleString('zh-CN')
  recipeNaming.value = true
}
async function saveAsRecipe() {
  if (!output.value) {
    confirm.alertError({ title: '无法保存配方', message: '当前没有可保存的产出，请先在工作台生成一次画面/剧情，再点「存为配方」。' })
    return
  }
  const name = (recipeNameDraft.value || '').trim() || '未命名配方'
  const tags = (usedTags.value || []).map((t) => t.zh || t.en).filter(Boolean)
  try {
    await API.creativeRecipeSave({
      name,
      note: (output.value.prompt_zh || output.value.logline || '').slice(0, 200),
      tag_ids: tags,
    })
    recipeNaming.value = false
    // 注意：不能用 confirm.ok（useConfirm.ok 仅关闭弹窗、不渲染），成功必须用 alertInfo 才有可见反馈
    confirm.alertInfo({ title: '已存为配方', message: `已存入「我的配方」（user_recipes），收录词条 ${tags.length} 个，可在「灵感收藏页 → 我的配方」查看与复用。` })
  } catch (e) {
    confirm.alertError({ title: '存为配方失败', message: e.message || String(e) })
  }
}

// ---- 重新生成（换 seed）：追加一条会话内出图记录（手册 2.2④ / 10.2 多轮迭代）----
async function regenWithSeed() {
  if (!currentSid.value || !output.value) return
  const seed = Math.floor(Math.random() * 1e9)
  try {
    await API.creativeSessionSaveOutput(currentSid.value, {
      image_url: '',
      variant: variantList.value[activeVariant.value]?.label || '主图',
      params: { ...output.value, seed },
    })
    await loadSession(currentSid.value, false)
    confirm.ok({ title: '已重新生成', message: `已用新 seed=${seed} 追加一条出图记录到「会话内出图历史」。` })
  } catch (e) {
    confirm.alertError({ title: '重新生成失败', message: e.message || String(e) })
  }
}

// ---- 会话库菜单 ----
async function libRename(s) {
  const name = await confirm.prompt({ title: '重命名会话', value: s.title, placeholder: '输入新名称' })
  if (name == null) return
  const trimmed = (name || '').trim()
  if (!trimmed) return
  try {
    await API.creativeSessionPatch(s.session_id, { title: trimmed })
    await refreshSessions()
    if (s.session_id === currentSid.value) titleDraft.value = trimmed
  } catch (e) { confirm.alertError({ title: '重命名失败', message: e.message }) }
}
async function libArchive(s) {
  try {
    await API.creativeSessionPatch(s.session_id, { status: '归档' })
    await refreshSessions()
  } catch (e) { confirm.alertError({ title: '归档失败', message: e.message }) }
}
async function libExport(s) {
  try {
    const r = await API.creativeSessionExport(s.session_id)
    const blob = new Blob([JSON.stringify(r.session, null, 2)], { type: 'application/json' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = (s.title || 'session') + '.json'
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) { confirm.alertError({ title: '导出失败', message: e.message }) }
}
async function libDelete(s) {
  const ok = await confirm.open({ title: '删除会话', message: '确定删除「' + s.title + '」？该操作不可恢复。', okText: '删除' })
  if (!ok) return
  try {
    await API.creativeSessionDelete(s.session_id)
    await refreshSessions()
    if (s.session_id === currentSid.value) { currentSid.value = null; current.value = null }
  } catch (e) { confirm.alertError({ title: '删除失败', message: e.message }) }
}
function jumpLatest() { followLatest.value = true; scrollLatest(true) }

// 上滑暂停跟随 / 到底自动恢复跟随
// 【2026-09-10 二次修复】旧实现「不在底部就永久停跟随」有致命缺陷：渲染变高、
// 滚动锚定、展开卡片等都会触发 scroll 事件并把 followLatest 关掉且**无法恢复**
// → 用户看到的就是"永远不会自动往上翻"。改为「只有用户主动滚动才暂停 + 到底自愈恢复」。
// 【2026-09-21 三次修复·用户报「生成中思考流滚动不了、看不到前面的信息」】
// 原实现开头有 `if (Date.now() - lastAutoScrollAt < 400) return` 的「程序化滚动忽略」过滤，
// 但跟随泵 followPump 每帧（≤16ms）都写 lastAutoScrollAt → 该早退**恒成立**，
// 用户滚动永远走不到下方判定，followLatest 关不掉 = 思考流被永久钉在底部。
// 已删除该时间窗过滤；用户滚动意图改由 onUserScrollIntent（wheel/touchmove/keydown）直接判定。
function onScroll(e) {
  const box = getThinkBox()
  if (!box) return
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40
  // 自愈：回到底部即恢复跟随（含停泵后用户滚回来、或上一轮暂停后的恢复）
  if (atBottom) {
    if (!followLatest.value) { followLatest.value = true; ensureFollowPump() }
    return
  }
  // 非底部：只有「用户主动滚动后远离底部」才暂停跟随；渲染变高/滚动锚定不误关
  const userDriven = (Date.now() - lastUserScrollAt < 900) ||
    (e && (e.type === 'wheel' || e.type === 'touchmove' || e.type === 'keydown'))
  if (userDriven && followLatest.value) { followLatest.value = false; stopFollowPump() }
}

watch(records, () => { if (followLatest.value) nextTick(scrollLatest) })

onMounted(async () => {
  await refreshSessions()
  if (sessions.value.length) await loadSession(sessions.value[0].session_id, true)
  else await newSession()
  // 绑定 scroll 监听到实时 .think-list（节点被重建时 bindScrollIfNeeded 自动换绑）
  bindScrollIfNeeded()
  // 用户滚动意图监听：只有它才允许暂停自动跟随（渲染变高/滚动锚定/跟随泵不算）。
  // wheel/touchmove/keydown 会冒泡到稳定的 .wb-center，绑它可保证 .think-list 重建后仍能识别用户滚动。
  centerBoundEl = document.querySelector('.wb-center')
  if (centerBoundEl) {
    centerBoundEl.addEventListener('wheel', onUserScrollIntent, { passive: true })
    centerBoundEl.addEventListener('touchmove', onUserScrollIntent, { passive: true })
    centerBoundEl.addEventListener('keydown', onUserScrollIntent)
  }
  // 主修复：用 MutationObserver 监听思考流 DOM 变化（绑定到稳定父容器 .wb-center，subtree 监听）。
  // 每次 DOM 变更（每 token）同步把内层 .think-list 滚到底——走 microtask，不依赖 rAF/布局时机，
  // 在 headless 与真实浏览器都稳定生效，彻底消除「突发更新间隙」造成的滞后（~200px）。
  // （rAF 泵在 headless 下不可靠、ResizeObserver 观察的是 fixed-height 滚动容器的固定边框盒不会触发，
  //  均不如 MutationObserver 直接监听内容变更来得稳。）
  attachFollowObserver()
  document.addEventListener('click', onDocClick) // 历史提问下拉：点外部关闭
  // 可用模型列表 + 各模型 token 消耗：失败不阻断（创作仍可用设置里的默认模型）
  loadModels().catch(() => {})
  // 角色列表（多角色库）
  loadRoles().catch(() => {})
  // 技能注册表（M2）
  loadSkills().catch(() => {})
  // MCP 服务注册表（M3）
  loadMcp().catch(() => {})
  loadUsage().catch(() => {})
})
onBeforeUnmount(() => {
  if (wsUnsub) wsUnsub()
  stopPolling()
  if (boundScrollBox) boundScrollBox.removeEventListener('scroll', onScroll)
  if (centerBoundEl) {
    centerBoundEl.removeEventListener('wheel', onUserScrollIntent)
    centerBoundEl.removeEventListener('touchmove', onUserScrollIntent)
    centerBoundEl.removeEventListener('keydown', onUserScrollIntent)
    centerBoundEl = null
  }
  if (thinkMO) { thinkMO.disconnect(); thinkMO = null }
  stopFollowPump()
  document.removeEventListener('click', onDocClick)
  window.removeEventListener('keydown', onMdViewerKeydown, true)
  window.removeEventListener('resize', onMdvWindowResize)
  // 清思考卡片 DOM 引用（防 Vue 卸载后闭包持有已 GC 元素）
  thinkCardRefs.value = {}
})
</script>

<style scoped>
/* 顶部角色选择器（与模型下拉同款紧凑样式）*/
.su-role { width: 190px; }
.su-role .ro-name { font-size: 13px; }
/* 当前角色已选技能 chips（M2：切角色 → skills 动态变化）
   2026-09-21：chip 本体保留（现渲染在底部输入框「＋」展开面板 .sk-pop 内），
   顶部栏容器 .ro-skills / .ro-mcp 已随「技能下沉」一并删除。*/
.ro-sk {
  font-size: 12px; padding: 0 10px; border-radius: 100px;
  background: var(--s-hover); color: var(--txt); border: none;
  white-space: nowrap;
}
/* M3：当前角色已绑定 MCP（切角色 → MCP 区动态变化）*/
.ro-mc {
  font-size: 12px; padding: 0 10px; border-radius: 100px;
  background: var(--s-hover); color: var(--s-muted); border: none;
  white-space: nowrap;
}
/* ---------- 顶部预设区 + 会话级锁定态（2026-09-17 用户要求）----------
   预设（角色 / 技能 / 模式）随会话固定：一旦开始过对话即锁定，避免中途改口径；
   模型下拉**不锁**（`.su-model.top` 不加任何 disabled），可随时换模型重试。 */
.wb-presets { display: inline-flex; align-items: center; gap: 12px; min-width: 0; flex-wrap: wrap; }
.wb-presets.locked :deep(.el-select__wrapper) { cursor: not-allowed; }
/* 锁定徽标：可点击（给出「新建会话」的出路），不是纯装饰 */
.preset-lock {
  display: inline-flex; align-items: center; gap: 4px;
  font-family: inherit; font-size: 11px; font-weight: 500;
  padding: 0 8px; border-radius: 999px; cursor: pointer;
  background: rgba(245, 158, 11, .1); color: var(--s-warning);
  border: 1px solid rgba(245, 158, 11, .3);
  transition: all .15s;
}
.preset-lock:hover { background: rgba(245, 158, 11, .15); }
.wb-select:disabled { opacity: .55; cursor: not-allowed; }
/* ============================================================
   创作工作台 · 清爽暗色专业主题（2026-09-09 视觉重构）
   参考来源：
   · SOLO / CodeBuddy 聊天界面（用户提供截图）—— 卡片间距、结构化输出、底部输入栏
   · shadcn-vue Dashboard/Sidebar (MIT) —— 卡片/侧边栏/徽章组件结构
   · OpenTu / AI Workstation（深色画布工作台）—— 三栏固定布局、状态点、输入条
   · ChatGPT/Claude —— 思考流气泡、折叠展开、跟随最新
   ============================================================ */
.workbench {display:flex;flex-direction:column;flex:1;min-height:0;color:var(--txt);--s-bg: #ffffff;--s-ink: #f5f5f5;--s-surface: #fafafa;--s-raised: #ffffff;--s-hover: #f0f0f0;--s-border: #e5e5e5;--s-border-sub: #f0f0f0;--s-border-strong: #d4d4d4;--s-muted: #737373;--s-subtle: #a3a3a3;--s-accent: #000000;--s-accent-2: #262626;--s-accent-text: #ffffff;--s-warn-text: #ffd78a;--s-proc-text: #a78bfa;--s-info-text: #a8b8ff;--s-green-text: #7ee3a8;--s-success: #3bd97f;--s-warning: #f5a623;--s-danger: #ff5f5f;--s-soft: rgba(255,255,255,.06);--s-soft-2: rgba(255,255,255,.03);--s-soft-3: rgba(255,255,255,.08)}
/* 深色模式变量覆盖 */
html.dark .workbench {
  --s-bg: #1a1a1a;
  --s-ink: #f0f0f0;
  --s-surface: #1a1a1a;
  --s-raised: #2a2a2a;
  --s-hover: rgba(255, 255, 255, 0.08);
  --s-border: #333333;
  --s-border-sub: #2a2a2a;
  --s-border-strong: #444444;
  --s-muted: rgba(255, 255, 255, 0.6);
  --s-subtle: rgba(255, 255, 255, 0.06);
  --s-accent: #f0f0f0;
  --s-accent-2: #4096ff;
  --s-accent-text: #1a1a1a;
  --s-warn-text: #faad14;
  --s-proc-text: #4096ff;
  --s-info-text: #4096ff;
  --s-green-text: #95de64;
  --s-success: #52c41a;
  --s-warning: #faad14;
  --s-danger: #ff4d4f;
  --s-soft: #2a2a2a;
  --s-soft-2: #222222;
  --s-soft-3: #333333;
}

/* ---------- 顶部工具栏 ---------- */
.wb-top {display:flex;align-items:center;gap:10px;padding:10px 14px;background:var(--s-surface);border-bottom:1px solid var(--s-border);flex-wrap:wrap}
.wb-btn {display:inline-flex;align-items:center;justify-content:center;gap:5px;background:var(--s-raised);color:var(--txt);border:1px solid var(--s-border);border-radius:8px;padding:6px 12px;cursor:pointer;font-size:12px;font-weight:600;line-height:1.2;transition:border-color .15s,background .15s,transform .1s}
.wb-btn:hover .wb-btn:hover{background:var(--s-hover);border-color:var(--s-border-strong)}
.wb-btn:hover:not(:disabled) { background: var(--s-hover); border-color: var(--s-border-strong); }
.wb-btn:active:not(:disabled) { transform: translateY(1px); }
.wb-btn:disabled { opacity: .45; cursor: not-allowed; }
.wb-btn.primary { background: var(--s-accent); border-color: transparent; color: var(--s-accent-text); }
.wb-btn.primary:hover { box-shadow: 0 4px 14px rgba(0,0,0,.15); }
.wb-btn.go { background: var(--s-success); border-color: transparent; color: #fff; }
.wb-btn.stop { background: var(--s-danger); border-color: transparent; color: #fff; }
.wb-btn.tiny {padding: 0 6px; font-size: 12px; border-radius: 6px;}
.wb-btn.active { background: var(--s-hover); border-color: var(--s-border-strong); color: var(--txt); }

.wb-title, .wb-select, .wb-input {
  background: var(--s-raised);
  border: 1px solid var(--s-border);
  color: var(--txt);
  border-radius: 8px;
  padding: 0 10px;
  font-size: 13px;
  outline: none;
  transition: all .15s;
}
.wb-title:focus, .wb-select:focus, .wb-input:focus { border-color: var(--s-border-strong); }
.wb-title { width: 140px; }
.wb-input { flex: 1; min-width: 180px; }
.wb-select { cursor: pointer; }

.wb-status {margin-left:auto;font-size:11px;padding:3px 10px;border-radius:999px;background:var(--s-raised);color:var(--s-muted);border:1px solid var(--s-border)}
.wb-step {font-size:11px;padding:3px 10px;border-radius:999px;background:#8a5cff1f;color:var(--txt);border:1px solid rgba(138,92,255,.25)}
.st-草稿 { color: var(--s-muted); }
.st-进行中 { color: var(--s-info-text); }
.st-已完成 { color: var(--s-success); }
.st-中断 { color: var(--s-warning); }
.st-归档 { color: var(--s-muted); }

/* ---------- 创意工坊全页文字可选中复制（仅此页面）---------- */
/* 覆盖 element-plus 默认 user-select: none（如 el-button/el-tabs/el-card） */
.workbench, .workbench * {
  -webkit-user-select: text !important;
  -moz-user-select: text !important;
  user-select: text !important;
  -webkit-user-drag: auto;
}
/* 按钮仍给 pointer 手感；输入控件按文本手势 */
.workbench .wb-btn, .workbench .chip-x, .workbench button {
  cursor: pointer;
}
.workbench input, .workbench textarea {
  cursor: text;
}

/* ---------- 三栏主体 ---------- */
.wb-body {display:grid;grid-template-columns:250px 1fr 320px;gap:12px;flex:1;min-height:0;padding:12px;background:var(--s-bg)}
.wb-body.no-left { grid-template-columns: 1fr 0; }
.wb-body.no-left.no-right { grid-template-columns: 1fr; }
.wb-left, .wb-right .wb-left, .wb-right{background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;overflow-y:auto;padding:12px}
.wb-left {display:flex;flex-direction:column;gap:12px}
.wb-right .wb-right{display:flex;flex-direction:column;transition:width .2s,transform .2s}
/* 【2026-09-10 三次修正】底部输入栏固定：.wb-center 不再整栏滚动（overflow-y:auto 会让
   记录增多时把追问输入栏顶出视口外）。改为 flex 列布局 + overflow:hidden，
   .think-list 作为唯一滚动区（flex:1 1 0）内部滚动，输入栏永远钉在栏底可见。 */
.wb-center {display:flex;flex-direction:column;min-height:0;overflow:hidden;gap:12px;align-items:center}
.wb-center > * { width: 100%; }
.wb-center > .wb-home { width: 100%; max-width: 800px; }
/* 无消息欢迎模式：输入框紧跟 chips，不贴底 */
.wb-center.home-mode > .wb-messages,
.wb-center.home-mode > .think-list { display: none; }
.wb-center.home-mode > .wb-home { flex: none; padding-top: 20px; }
.wb-center.home-mode > .wb-chat { width: 100%; max-width: 800px; flex: none; }
.wb-center.home-mode { justify-content: flex-start; }

/* ---------- 侧边栏卡片 ---------- */
.wb-card .wb-card{background:var(--s-raised);border:1px solid var(--s-border-sub);border-radius:10px;padding:12px}
.wb-card.warn { background: rgba(245,166,35,.08); }
.wb-card h4 {margin:0 0 10px;font-size:13px;font-weight:700;color:var(--txt);display:flex;align-items:center;gap:6px;letter-spacing:.3px}
.badge {background:#8a5cff2e;color:var(--txt);border-radius:999px;padding:1px 7px;font-size:10px;font-weight:700}
.badge.warn { background: rgba(245,166,35,.18); color: var(--s-warning); }
.wb-empty {color:var(--s-muted);font-size:12px;padding:10px 0;text-align:center}
/* 等待期空态（running 且无任何记录）：复用思考流的呼吸点，让「正在思考」在 0 记录时也可见 */
.wb-empty.live {color:var(--txt-2, var(--s-muted))}
.wb-empty-dot {
  display: inline-block; width: 8px; height: 8px; margin-right: 8px; vertical-align: middle;
  border-radius: 50%; background: var(--s-accent); animation: pulse 1.2s infinite;
}

/* ---------- 命中词 chips ---------- */
.chip-list, .miss-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 1px; }

/* ---------- 命中词 / 缺词：分类分组 + caret 折叠 ---------- */
.tag-group { margin-bottom: 6px; }
.tag-group:last-child { margin-bottom: 0; }
.tg-head { display: flex; align-items: center; gap: 6px; padding: 4px 0; }
/* 折叠/展开唯一入口：只有这个 › 按钮响应，点分类名/词条不会折叠（便于选中复制） */
.tg-caret {
  width: 5px; height: 5px; flex-shrink: 0;
  border: none; background: transparent;
  border-radius: 0; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--s-muted); font-size: 4px; line-height: 5px;
  cursor: pointer;
  transition: all .15s;
  transform: rotate(90deg);
}
.tg-caret.collapsed { transform: rotate(0deg); }
.tg-caret:hover { background: var(--s-hover); color: var(--txt); }
.tg-caret:active { transform: scale(.92) rotate(90deg); }
.tg-caret.collapsed:active { transform: scale(.92) rotate(0deg); }
.tg-name { flex: 1; min-width: 0; font-size: 12px; font-weight: 500; color: var(--txt); }
.tg-count { font-size: 11px; color: var(--s-muted); font-variant-numeric: tabular-nums; }
/* 分组内的列表缩进一点，视觉上从属于分类标题 */
.tag-group .chip-list, .tag-group .miss-list { padding-left: 4px; }
.chip {
  display: flex; align-items: center; gap: 0;
  background: var(--s-hover);
  border: none;
  border-radius: 0;
  padding: 0;
  transition: all .15s;
}
.chip:hover { background: var(--s-border); }
.chip.hit { border-left: 3px solid var(--s-success); }
.chip-zh { color: var(--txt); font-size: 12px; font-weight: 500; }
.chip-en { color: var(--s-muted); font-size: 10px; flex: 1; }
.chip-x {
  background: none; border: none;
  color: var(--s-muted); cursor: pointer; font-size: 12px;
  padding: 2px 6px; border-radius: 4px;
}
.chip-x:hover { color: var(--s-danger); background: rgba(255,95,95,.12); }

/* ---------- 缺词建议 ---------- */
.miss {
  background: rgba(245,158,11,.08);
  border: none;
  border-radius: 0;
  padding: 0;
}
.miss-zh { color: var(--s-warning); font-size: 12px; font-weight: 500; }
.miss-cat {
  margin-left: 6px; font-size: 11px; color: var(--s-muted);
  background: var(--s-hover);
  padding: 2px 6px; border-radius: 4px;
}
.miss-reason { font-size: 11px; color: var(--s-muted); margin: 4px 0 0; line-height: 1.5; }

/* ---------- 中栏画布 ---------- */
.wb-canvas {flex:1;min-height:0;overflow-y:auto;background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;padding:16px}
.wb-canvas-empty { text-align: center; color: var(--s-muted); padding: 70px 20px; }
.wb-canvas-empty .big { font-size: 52px; margin-bottom: 12px; filter: grayscale(.3); }
.wb-canvas-empty .sub { font-size: 12px; opacity: .75; margin-top: 6px; }
.wb-nodes { list-style: none; margin: 0; padding: 0 0 0 10px; border-left: 1px solid var(--s-border); }
.wb-node {
  display: flex; gap: 12px; align-items: flex-start;
  padding: 10px 0; position: relative; cursor: pointer;
  border-radius: 10px;
  transition: background .15s;
}
.wb-node:hover { background: var(--s-soft-2); }
.wb-node::before {
  content: ''; position: absolute; left: -11px; top: 17px;
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--s-border);
  border: 2px solid var(--s-surface);
  box-sizing: border-box;
}
.wb-node.st-done::before { background: var(--s-success); }
.wb-node.st-run::before { background: var(--s-accent); animation: pulse 1.4s infinite; }
.wb-node.st-warn::before { background: var(--s-warning); }
.wb-node.st-fail::before { background: var(--s-danger); }
@keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: .35; } }
.node-ico { font-size: 16px; width: 22px; text-align: center; flex-shrink: 0; filter: grayscale(.2); }
.node-main { flex: 1; min-width: 0; }
.node-title { color: var(--txt); font-size: 13px; font-weight: 600; }
.node-prompt { color: var(--s-muted); font-size: 12px; margin-top: 4px; line-height: 1.5; }
.node-sub { color: var(--s-muted); font-size: 11px; margin-top: 3px; }
.node-state { font-size: 13px; color: var(--s-muted); white-space: nowrap; }
.ns-label { font-size: 10px; font-style: normal; margin-left: 4px; color: var(--s-muted); }

/* 节点语义高亮更克制 */
.nd-think { background: rgba(138,92,255,.08); border-radius: 10px; padding-left: 8px; }
.nd-think .node-title { color: var(--txt); }
.nd-intent { background: rgba(106,130,255,.08); border-radius: 10px; padding-left: 8px; }
.nd-intent .node-title { color: var(--s-info-text); }

/* 节点内联快照 */
.node-detail {
  background: var(--s-bg);
  border: 1px solid var(--s-border);
  border-radius: 10px;
  padding: 10px; margin-top: 8px;
  font-size: 12px; color: var(--txt);
  white-space: pre-wrap; word-break: break-word;
}
.nd-row { color: var(--txt); margin: 4px 0; line-height: 1.5; }
.nd-row span { display: inline-block; min-width: 42px; color: var(--s-muted); margin-right: 6px; }
.nd-pre {
  color: var(--s-muted); white-space: pre-wrap; word-break: break-word;
  margin: 6px 0 0; font-size: 12px; line-height: 1.55;
  background: var(--s-ink); padding: 10px; border-radius: 8px;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
.nd-tags { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }
.nd-hit { background: rgba(59,217,127,.1); border: 1px solid rgba(59,217,127,.25); border-radius: 6px; padding: 3px 7px; font-size: 11px; color: var(--s-green-text); }
.nd-hit i { color: var(--s-muted); font-style: normal; }
.nd-muted { color: var(--s-muted); }
.nd-fact { background: rgba(255,196,0,.08); border: 1px solid rgba(255,196,0,.22); border-radius: 6px; padding: 4px 8px; margin: 4px 0; line-height: 1.5; }
.nd-fact b { color: var(--s-warn-text); margin-right: 6px; }
.nd-hit em { color: var(--s-warning); font-style: normal; font-size: 10px; margin-left: 4px; }
.nd-warn { color: var(--s-warning); margin-top: 6px; }
.nd-neg { color: var(--s-warning); }

/* ---------- 多轮 / 成品 / 追问 / 指标 ---------- */
.wb-round-div { list-style: none; display: flex; align-items: center; gap: 10px; margin: 16px 0 8px; color: var(--s-muted); font-size: 11px; }
.wb-round-div::after { content: ''; flex: 1; height: 1px; background: var(--s-border); }
.wb-round-div span { background: rgba(138,92,255,.12); color: var(--txt); border-radius: 999px; padding: 3px 12px; }
.out-round { font-size: 11px; color: var(--txt); font-weight: 400; margin-left: 6px; }
.out-rounds { display: flex; gap: 5px; flex-wrap: wrap; margin: 8px 0 4px; }
.th-round { font-size: 10px; color: #fff; background: rgba(138,92,255,.75); border-radius: 6px; padding: 1px 6px; }

/* 底部对话输入栏：首次主题输入 / 追问润色共用同一套大 textarea 样式（参考文生图 PromptTextarea） */
.wb-chat .wb-chat{background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;padding:12px;flex:none;width:100%;max-width:768px;margin:0 auto;position:relative}

/* ===== 记忆与上下文面板（M3/M4）===== */
.mem-mask {
  position: fixed; inset: 0; z-index: 4000;
  background: rgba(0, 0, 0, .55); display: flex; align-items: center; justify-content: center;
  outline: none;
}
.mem-dlg {
  width: min(720px, 92vw); max-height: 86vh; display: flex; flex-direction: column;
  background: var(--bg, #0e1016); border: 1px solid var(--s-border); border-radius: 16px;
  box-shadow: 0 20px 60px rgba(0, 0, 0, .5); overflow: hidden;
}
.mem-head { display: flex; align-items: center; justify-content: space-between; padding: 12px 16px; border-bottom: 1px solid var(--s-border); }
.mem-title { font-size: 15px; font-weight: 700; color: var(--txt); }
.mem-tabs { display: flex; gap: 4px; padding: 8px 12px 0; border-bottom: 1px solid var(--s-border); }
.mem-tabs button {
  background: transparent; border: none; color: var(--s-muted); font-size: 13px;
  padding: 8px 14px; cursor: pointer; border-bottom: 2px solid transparent; border-radius: 6px 6px 0 0;
}
.mem-tabs button.on { color: var(--s-accent-text, #b79bff); border-bottom-color: var(--s-accent, #8a5cff); font-weight: 600; }
.mem-body { padding: 14px 16px; overflow-y: auto; }
/* 核心记忆 */
.mc-bar, .mn-bar { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
.mc-stat { font-size: 12px; color: var(--s-muted); margin-right: auto; }
.mc-edit { background: var(--s-surface); border: 1px solid var(--s-border); border-radius: 10px; padding: 12px; margin-bottom: 12px; display: flex; flex-direction: column; gap: 8px; }
.mc-pin { font-size: 12px; color: var(--s-muted); display: flex; align-items: center; gap: 6px; }
.mc-edit-actions { display: flex; gap: 8px; }
.mc-item, .mn-item { background: var(--s-surface); border: 1px solid var(--s-border); border-radius: 10px; padding: 10px 12px; margin-bottom: 10px; }
.mc-item.pinned { border-left: 3px solid var(--s-accent, #8a5cff); }
.mci-top { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.mci-title { font-weight: 600; color: var(--txt); }
.mci-id { font-size: 11px; color: var(--s-muted); font-family: monospace; }
.mci-pin { margin-left: auto; }
.mci-content { font-size: 13px; color: var(--txt); white-space: pre-wrap; word-break: break-word; line-height: 1.5; max-height: 200px; overflow-y: auto; }
.mci-meta { font-size: 11px; color: var(--s-muted); margin: 6px 0; }
.mci-actions, .mni-actions { display: flex; gap: 8px; }
/* 本会话仪表 */
/* 上下文使用指示器 */
.ms-gauge {
  border: 1px solid var(--s-border); border-radius: 12px; padding: 12px; margin-bottom: 14px;
  background: var(--s-surface); --g-c: #67c23a;
}
.ms-gauge.warn { --g-c: #e6a23c; border-color: rgba(230, 162, 60, .45); }
.ms-gauge.danger { --g-c: #f56c6c; border-color: rgba(245, 108, 108, .5); }
.msg-top { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.msg-top b { font-size: 20px; color: var(--g-c); font-variant-numeric: tabular-nums; }
.msg-text { font-size: 12px; color: var(--txt); font-variant-numeric: tabular-nums; }
.msg-remain { margin-left: auto; font-size: 11px; color: var(--s-muted); font-variant-numeric: tabular-nums; }
.msg-bar { height: 8px; border-radius: 6px; background: rgba(255, 255, 255, .08); overflow: hidden; }
.msg-bar i { display: block; height: 100%; border-radius: 6px; background: var(--g-c); transition: width .35s ease; }
.ms-gauge.danger .msg-bar i { animation: ctxPulse 1.4s ease-in-out infinite; }
@keyframes ctxPulse { 0%, 100% { opacity: 1 } 50% { opacity: .55 } }
.msg-foot { margin-top: 8px; font-size: 11px; color: var(--s-muted); }
/* 底部输入栏右上角的上下文进度圈：默认只有圆环+百分比，悬停/聚焦显示详情 */
.wb-chat .wb-chat{background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;padding:12px;flex:none;width:100%;max-width:768px;margin:0 auto;position:relative}
.ctx-ring {
  position: absolute; right: 10px; top: 8px; width: 36px; height: 36px;
  cursor: pointer; z-index: 30; --g-c: #67c23a;
  border-radius: 50%;
  outline: none;
}
.ctx-ring.warn { --g-c: #e6a23c; }
.ctx-ring.danger { --g-c: #f56c6c; }
.ctx-ring svg { width: 100%; height: 100%; transform: rotate(-90deg); display: block;
  filter: drop-shadow(0 2px 6px rgba(0, 0, 0, .45)); }
.cr-bg { fill: var(--s-surface, #16181f); stroke: rgba(255, 255, 255, .12); stroke-width: 3.6; }
.cr-fg { fill: none; stroke: var(--g-c); stroke-width: 3.6; stroke-linecap: round;
  transition: stroke-dashoffset .45s ease, stroke .3s ease; }
.ctx-ring.danger .cr-fg { animation: ctxPulse 1.4s ease-in-out infinite; }
.cr-num {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  font-size: 9.5px; font-weight: 700; color: var(--g-c); font-variant-numeric: tabular-nums;
  pointer-events: none;
}
.cr-tip {
  display: none; position: absolute; top: calc(100% + 10px); right: 0;
  min-width: 240px; max-width: 300px; padding: 10px 12px; gap: 5px;
  flex-direction: column; border-radius: 10px; z-index: 40;
  background: var(--bg, #0e1016); border: 1px solid var(--s-border);
  box-shadow: 0 12px 32px rgba(0, 0, 0, .5);
  font-size: 12px; color: var(--txt);
}
.cr-tip b { font-variant-numeric: tabular-nums; }
.crt-row { font-size: 11px; color: var(--s-muted); }
.crt-row.warn { color: var(--g-c); }
.ctx-ring.open .cr-tip, .ctx-ring:hover .cr-tip, .ctx-ring:focus-visible .cr-tip { display: flex; }
.ms-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 14px; }
.ms-stats > div { background: var(--s-surface); border: 1px solid var(--s-border); border-radius: 10px; padding: 10px; text-align: center; }
.ms-stats b { display: block; font-size: 18px; color: var(--s-accent-text, #b79bff); font-variant-numeric: tabular-nums; }
.ms-stats span { font-size: 11px; color: var(--s-muted); }
.ms-compact { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; flex-wrap: wrap; }
.ms-hint { font-size: 11px; color: var(--s-muted); }
.ms-summary .ms-sum-h { font-size: 12px; color: var(--s-muted); margin-bottom: 6px; }
.ms-ok { font-size: 12px; color: #67c23a; margin-left: 8px; }
/* 笔记 */
.mn-item.pinned { border-left: 3px solid #67c23a; }
.mni-content { font-size: 13px; color: var(--txt); white-space: pre-wrap; word-break: break-word; line-height: 1.5; }
.mni-auto { display: inline-block; font-size: 10px; line-height: 1; padding: 2px 5px; margin-right: 6px;
  border-radius: 5px; background: rgba(138, 92, 255, 0.14); color: #8a5cff; border: 1px solid rgba(138, 92, 255, 0.35);
  vertical-align: middle; transform: translateY(-1px); }
.mni-meta { font-size: 11px; color: var(--s-muted); margin: 6px 0; }
/* 记录卡片记笔记按钮 */
.th-note {
  margin-left: auto; background: transparent; border: 1px solid var(--s-border); border-radius: 6px;
  color: var(--s-muted); font-size: 12px; padding: 0 6px; line-height: 18px; cursor: pointer;
}
.th-note:hover { color: var(--s-accent-text, #b79bff); border-color: var(--s-accent, #8a5cff); }
.rf-head { display: flex; align-items: baseline; gap: 8px; font-size: 13px; color: var(--txt); margin-bottom: 10px; flex-wrap: wrap; }
.rf-hint { font-size: 12px; color: var(--s-muted); line-height: 1.5; padding: 4px 0; }
.chat-box .chat-box{position:relative;border-radius:24px;background:var(--s-raised);border:1px solid var(--s-border);padding:14px 16px 52px;box-shadow:0 12px 32px -8px #0000001f,0 2px 8px #0000000a;min-height:96px;transition:all .2s ease}
.chat-box:focus-within {
  border-color: var(--s-border-strong);
  box-shadow: 0 8px 32px -8px rgba(0,0,0,.12), 0 2px 8px rgba(0,0,0,.06);
}
.chat-area .chat-area{display:block;width:100%;min-height:56px;max-height:220px;background:transparent;border:0;color:var(--txt);font-size:14px;line-height:1.6;resize:none;outline:none;padding:0;white-space:pre-wrap;word-break:break-word;overflow-y:auto;font-family:inherit}
.chat-area::placeholder .chat-area::placeholder{color:var(--s-muted);font-size:14px;opacity:.6}
.chat-area:disabled { opacity: .6; cursor: not-allowed; }
.chat-send .chat-send{position:absolute;right:12px;bottom:12px;width:36px;height:36px;padding:0;border-radius:50%;border:none;background:var(--s-hover);color:var(--s-muted);font-size:16px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;transition:background .15s,color .15s}
.chat-send:hover .chat-send:hover{background:var(--s-hover);color:var(--s-muted)}
.chat-send:hover:not(:disabled) { background: var(--s-accent); color: var(--s-accent-text); }
.chat-send:disabled { opacity: 0.5; cursor: not-allowed; }
.chat-send:hover:not(:disabled) { box-shadow: 0 4px 14px rgba(138,92,255,.3); }
.chat-send:active:not(:disabled) { transform: translateY(1px); }
.chat-send:disabled { opacity: .45; cursor: not-allowed; background: var(--s-border); }
.chat-toolbar { display: flex; justify-content: flex-end; gap: 8px; margin-bottom: 8px; padding-right: 44px; /* 右上角让位给上下文进度圈 */ }
/* ---------- 输入框左下角「＋」技能展开器（2026-09-21：技能从顶部栏下沉）----------
   「＋」贴在输入框左下角（与右下角 .chat-send 对称），点击后在**其上方**弹出 .sk-pop；
   弹层向上展开，仍在 .wb-center 内（其 overflow:hidden 不裁切，与 .out-body 同策略）。 */
.cb-tools { position: absolute; left: 1px; bottom: 1px; z-index: 6; }
.sk-exp { position: relative; }
.cb-plus .cb-plus{position:relative;width:32px;height:32px;padding:0;display:inline-flex;align-items:center;justify-content:center;border:1px solid var(--s-border);background:var(--s-surface);border-radius:8px;color:var(--txt);font-size:18px;cursor:pointer;transition:background .15s,border-color .15s,color .15s}
.cb-plus:hover .cb-plus:hover{border-color:var(--s-accent);color:var(--s-accent)}
.cb-plus:hover .cb-plus:hover{border-color:var(--s-accent);color:var(--s-accent)}
.cb-plus:active { transform: scale(.95); }
.cb-plus.on { background: var(--s-accent); color: var(--s-accent-text); }
/* 能力总数角标（技能 + 连接器） */
.cb-plus-n {
  position: absolute; top: 0; right: 0;
  min-width: 3px; height: 3px; padding: 0;
  border-radius: 2px; background: var(--s-accent); color: var(--s-accent-text);
  font-size: 2px; font-weight: 600; line-height: 3px; text-align: center;
  font-variant-numeric: tabular-nums;
}
.sk-pop .sk-pop{position:absolute;bottom:calc(100% + 8px);left:0;width:320px;max-height:320px;overflow-y:auto;background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;box-shadow:0 10px 32px #00000073;padding:10px 12px;z-index:2600;display:flex;flex-direction:column;gap:2px}
.sk-pop-item .sk-pop-item{border:none;background:transparent;text-align:left;color:var(--txt);font-size:12px;line-height:1.5;padding:6px 10px;border-radius:8px;cursor:pointer;transition:background .15s;width:100%}
.sk-pop-item:hover .sk-pop-item:hover{background:var(--s-soft)}
.skp-head {
  display: flex; align-items: baseline; justify-content: space-between; gap: 0;
  padding-bottom: 0; border-bottom: 1px solid var(--s-border);
}
.skp-title { font-size: 2px; font-weight: 600; color: var(--txt); }
.skp-role { font-size: 11px; color: var(--s-muted); max-width: 62%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.skp-sec { display: flex; flex-direction: column; gap: 0; }
.skp-label { font-size: 12px; font-weight: 600; color: var(--s-muted); }
.skp-n { color: var(--txt); font-variant-numeric: tabular-nums; }
.skp-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.skp-empty { font-size: 12px; color: var(--s-muted); }
/* /skill 斜杠触发说明（技能运行时，深浅主题通用） */
.skp-hint { font-size: 11px; line-height: 1.6; color: var(--s-muted); }
.skp-hint code {
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
  font-size: 12px; color: var(--s-proc-text);
  background: var(--s-hover); border-radius: 4px; padding: 2px 6px;
}
.skp-foot { display: flex; align-items: center; justify-content: space-between; gap: 0; padding-top: 0; border-top: 1px solid var(--s-border); }
.skp-lock { font-size: 11px; color: var(--s-warning); }

.wb-output {
  position: relative;
  background: var(--s-surface);
  border: 1px solid var(--s-border);
  border-radius: 12px;
  padding: 8px 14px;
  z-index: 5;
}
/* 展开态：成品内容从 bar 向上弹出为浮层，像下拉框一样覆盖在思考流上方，不占用思考流高度 */
.out-body {
  position: absolute;
  bottom: calc(100% + 8px);
  left: 0;
  right: 0;
  max-height: min(55vh, 560px);
  overflow-y: auto;
  background: var(--s-surface);
  border: 1px solid var(--s-border);
  border-radius: 12px;
  box-shadow: 0 -8px 30px rgba(0,0,0,.35);
  padding: 12px 14px;
  z-index: 10;
  /* 2026-09-22 修复：剧本卡/分镜卡/画面卡展开后需要自身可滚动。
     之前用 pointer-events:none 让滚轮穿透到思考流，结果导致浮层内的 overflow-y:auto
     完全收不到滚轮/拖拽滚动条事件，长内容无法滚动。
     现恢复默认 pointer-events，浮层自身可滚；用户仍可折叠浮层查看思考流。 */
}
/* 保留控件显式 pointer-events:auto（兼容性兜底：若外层未来再设 none，按钮仍可点） */
.out-body .out-actions,
.out-body button,
.out-body a { pointer-events: auto; }
.out-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
/* 成品文件实体徽标（Phase 3：生成结果存为文件） */
.out-file { font-size: 11px; padding: 1px 8px; border-radius: 999px; white-space: nowrap;
  background: rgba(63,162,255,.15); color: var(--s-info-text);
  border: 1px solid rgba(63,162,255,.35); }
.out-head h4 { margin: 0; color: var(--txt); font-size: 14px; }
.out-head-right { display: flex; align-items: center; gap: 10px; }
.variants { display: flex; gap: 5px; }
/* 折叠/展开按钮：纯 chevron 单字（无"展开/折叠"文字） + 触摸高亮 + 焦点环（键盘可达） */
.out-toggle {
  flex-shrink: 0;
  width: 28px; height: 28px;
  border: 1px solid var(--s-border); background: var(--s-raised);
  border-radius: 8px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--s-muted);
  font-size: 14px; line-height: 1;
  cursor: pointer;
  transition: background-color .15s, color .15s, border-color .15s, transform .12s;
}
.out-toggle .toggle-icon { display: inline-block; transition: transform .2s; }
.out-toggle:hover { background: rgba(138, 92, 255, .14); color: var(--txt); border-color: var(--s-accent); }
.out-toggle:active { background: rgba(138, 92, 255, .24); transform: scale(.95); }
.out-toggle:focus-visible { outline: 2px solid var(--s-accent); outline-offset: 1px; }
/* 折叠态：成品区变成 30px 高的薄 bar，紧贴下面的对话输入栏
   - 用 display:flex + min-height:30px 强制撑开（避免被 padding 0 压扁成 1px）
   - border-bottom:0 + margin-bottom:-12px 抵消父容器 .wb-center 的 flex gap:12px（视觉无缝）
   - 上方圆角 12px 跟 wb-chat 顶圆角呼应
   - .out-body display:none，.out-head 居中填满 */
.wb-output.collapsed {
  padding: 0;
  min-height: 30px;
  display: flex;
  align-items: center;
  border-bottom: 0;
  border-radius: 12px 12px 0 0;
  margin-bottom: -12px;
}
.wb-output.collapsed .out-head {
  padding: 0 12px;
  width: 100%;
  gap: 8px;
}
.wb-output.collapsed .out-head h4 { font-size: 13px; }
.wb-output.collapsed .out-round { font-size: 11px; }
.wb-output.collapsed .variants { display: none; }
.wb-output.collapsed .out-body { display: none; }
.out-zh { color: var(--txt); font-size: 14px; margin: 10px 0 6px; line-height: 1.6; }
.out-title { font-weight: 600; font-size: 14px; color: var(--txt); margin: 4px 0 2px; }
.out-en {
  background: var(--s-ink);
  border: 1px solid var(--s-border-sub);
  border-radius: 10px;
  padding: 12px 14px;
  color: var(--txt); font-size: 12px; line-height: 1.7;
  white-space: pre-wrap; word-break: break-word;
  max-height: 240px; overflow: auto;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
.out-neg { color: var(--s-warning); font-size: 12px; margin: 8px 0; padding: 8px; background: rgba(245,166,35,.06); border-radius: 8px; }
.out-actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 12px; }
.out-recipe-name { display: flex; gap: 8px; align-items: center; margin-top: 10px; flex-wrap: wrap; }
.out-recipe-name .wb-input { flex: 1; min-width: 160px; width: auto; }
/* 剧本卡 / 分镜卡（非 image scope） */
/* 梗概限高：历史脏数据（梗概=整篇回答）展开时也不许无限铺开盖住思考流 */
.out-logline { color: var(--txt); font-size: 14px; margin: 10px 0 6px; line-height: 1.6; max-height: 34vh; overflow: auto; }
.ol-more {
  margin-left: 6px; border: 0; background: transparent; cursor: pointer;
  color: var(--el-color-primary); font-size: 12px; padding: 0;
}
.ol-more:hover { text-decoration: underline; }
.out-block { margin-top: 12px; }
.ob-h { font-size: 12px; font-weight: 700; color: var(--el-color-primary); margin-bottom: 6px; }
.ob-row { color: var(--txt); font-size: 13px; line-height: 1.7; }
.ob-scene { border: 1px solid var(--s-border); border-radius: 10px; padding: 8px 10px; margin-bottom: 8px; background: var(--s-raised); }
.ob-scene-h { font-size: 12px; color: var(--s-muted); margin-bottom: 4px; }
.ob-action { color: var(--txt); font-size: 13px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.ob-dlg { color: var(--s-accent, #d98ad9); font-size: 13px; margin-top: 4px; }
.nd-block { font-size: 11px; font-weight: 700; color: var(--el-color-primary); margin: 6px 0 4px; }
.out-history { margin-top: 12px; }
.oh-title { font-size: 12px; color: var(--s-muted); margin-bottom: 8px; }
.oh-list { display: flex; gap: 8px; flex-wrap: wrap; }
.oh-item {
  position: relative; width: 76px; height: 76px; border-radius: 10px; overflow: hidden;
  border: 1px solid var(--s-border); display: flex; align-items: center; justify-content: center;
  background: var(--s-raised);
}
.oh-item img { width: 100%; height: 100%; object-fit: cover; }
.oh-ph { font-size: 10px; color: var(--s-muted); text-align: center; padding: 4px; }
.oh-variant { position: absolute; bottom: 3px; left: 4px; font-size: 10px; color: #fff; background: rgba(0,0,0,.55); border-radius: 4px; padding: 0 5px; }
.oh-seed { position: absolute; top: 3px; right: 4px; font-size: 9px; color: #fff; background: rgba(0,0,0,.55); border-radius: 4px; padding: 0 4px; }

/* ---------- AI 消息（对标自由画布 aichat 聊天流）：头像 + 可折叠「已完成(N步)」思考条 + 回答正文 ---------- */
.ai-msg { display: flex; gap: 10px; align-items: flex-start; margin: 6px 0 12px; }
.ai-avatar {
  flex: none; width: 32px; height: 32px; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  background: var(--s-hover); border: none; font-size: 18px;
}
.ai-msg.live .ai-avatar { box-shadow: 0 0 0 3px rgba(0,0,0,.06); }
/* 加载动画（与「惟微」Logo 同源：双弧 + 中点）：生成中替代 🤖 头像，整体旋转 + 中点呼吸 */
.ai-load { --al-arc: #4f46e5; --al-dot: #0891b2; width: 26px; height: 26px; display: block; animation: ai-spin 1.1s linear infinite; }
.ai-load .al-arc { fill: none; stroke: var(--al-arc); stroke-width: 2.6; stroke-linecap: round; }
.ai-load .al-arc2 { opacity: .45; }
.ai-load .al-dot { fill: var(--al-dot); animation: ai-breath 1.1s ease-in-out infinite; }
html.dark .ai-load { --al-arc: #818cf8; --al-dot: #22d3ee; }
@keyframes ai-spin { to { transform: rotate(360deg); } }
@keyframes ai-breath { 0%, 100% { opacity: .3; } 50% { opacity: 1; } }
.ai-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px; }
/* 思考步骤条：折叠态一行徽标；展开后逐步骤 + 指标 + 能力 */
.ai-steps { border: 1px solid var(--s-border-sub); border-radius: 10px; background: var(--s-raised); overflow: hidden; flex: none; }
.steps-bar {
  display: flex; align-items: center; gap: 8px; width: 100%;
  border: 0; background: transparent; color: var(--txt);
  font-size: 12.5px; font-weight: 600; padding: 8px 10px; cursor: pointer; text-align: left;
}
.steps-bar:hover { background: var(--s-hover); }
.steps-bar.warn { color: var(--s-danger, #ff6b6b); }
.steps-caret { display: inline-block; color: var(--s-muted); font-size: 14px; transition: transform .15s; transform: rotate(0deg); }
.steps-caret.open { transform: rotate(90deg); }
.steps-live-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--s-accent); animation: pulse 1.2s infinite; }
/* WorkBuddy 三点加载动画 */
.loading-dots::after {
  content: "";
  animation: cb-dots 1s steps(4, end) infinite;
}
@keyframes cb-dots {
  0%, 20% { content: ""; }
  40% { content: "."; }
  60% { content: ".."; }
  80%, 100% { content: "..."; }
}
.steps-detail { padding: 4px 10px 10px; display: flex; flex-direction: column; gap: 2px; border-top: 1px solid var(--s-border-sub); }
/* 【对齐官方 2026-09-28】ThinkingStepItem 左边框语义：running → warning、failed → error；
   官方 `border-l-2 border-warning` / `border-l-2 border-error`，颜色沿用平台令牌。 */
.step-item { border-radius: 8px; padding-left: 0; }
.step-item.run { border-left: 2px solid var(--s-warning, #f5a623); }
.step-item.fail { border-left: 2px solid var(--s-danger, #ff5f5f); }
.step-item.run .step-ico, .step-item.run .step-label-long { color: var(--s-warning, #f5a623); }
.step-item.fail .step-ico, .step-item.fail .step-label { color: var(--s-danger, #ff5f5f); }
.step-row { display: flex; align-items: center; gap: 6px; }
.step-main {
  flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px;
  border: 0; background: transparent; color: var(--txt);
  font-size: 12.5px; padding: 4px 6px; border-radius: 6px; cursor: pointer; text-align: left;
}
.step-main:hover { background: var(--s-hover); }
.step-ico { flex: none; }
/* 官方 `leading-relaxed wrap-break-word`：步骤文本允许换行，长文本靠前端 150 字截断控制长度 */
.step-label { flex: 1; min-width: 0; white-space: normal; overflow-wrap: break-word; }
.step-label-long { color: var(--txt-2, var(--s-muted)); }
.step-dur, .step-time { flex: none; color: var(--s-muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.steps-meta {
  display: flex; flex-wrap: wrap; gap: 4px 12px; padding: 6px 6px 2px;
  color: var(--s-muted); font-size: 11.5px; font-variant-numeric: tabular-nums;
}
/* 消息正文里的记录卡去掉卡片壳，贴近聊天文本（aichat 形态；保留 hover 语义与展开能力） */
.think.in-msg { background: transparent; border: none; border-left: none; padding: 2px 0 4px; }
.think.in-msg:hover { background: transparent; border-color: transparent; }
.think.in-msg .th { opacity: .8; }

/* ---------- 思考流·本轮指标/能力（收进步骤条折叠区） ---------- */
.rh-caps {
  display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px;
  margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--s-border);
  font-size: 11px; color: var(--s-muted);
}
.rh-cap-label { font-weight: 600; color: var(--s-muted); }
.rh-cap-label.rh-sk { margin-left: 8px; }
.rh-tool {
  display: inline-flex; align-items: center; gap: 2px;
  background: rgba(138, 92, 255, .12); color: var(--txt);
  border: 1px solid var(--s-border); border-radius: 999px; padding: 1px 8px;
}
.rh-tool.miss { background: rgba(245, 108, 108, .14); color: #e06b6b; }
.rh-tool.dim { background: transparent; color: var(--s-muted); border-style: dashed; }
.rh-mcp { display: inline-flex; align-items: center; background: rgba(64, 158, 255, .14); color: #4ea0ff; border: 1px solid var(--s-border); border-radius: 999px; padding: 1px 8px; }
.rh-sk-b { display: inline-flex; align-items: center; background: rgba(103, 194, 58, .16); color: #67c23a; border: 1px solid var(--s-border); border-radius: 999px; padding: 1px 8px; }

/* ---------- 底部创作设置：模型 / 流式 / 角色 / 测试 ---------- */
.wb-setup {
  background: var(--s-surface);
  border: 1px solid var(--s-border);
  border-radius: 12px;
  padding: 12px;
  display: flex; flex-direction: column; gap: 10px;
}
.su-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 13px; color: var(--txt); font-weight: 600; }
.su-hint { font-size: 11px; color: var(--s-muted); font-weight: 400; }
.su-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.su-label { font-size: 12px; color: var(--s-muted); min-width: 60px; }
/* 紧凑下拉：固定 280px，不再随容器拉伸（原生 select 130 项会撑满视口） */
.su-model { width: 280px; flex: none; }
/* 顶部工具栏里的模型下拉：紧凑，避免挤占输入框（用户要求单独放出来） */
.su-model.top { width: 190px; }
/* 限制面板高度 + 选项内 token 消耗行 */
:deep(.creative-model-popper) { max-width: 340px; }
:deep(.creative-model-popper .el-select-dropdown__wrap) { max-height: 320px; }
.mo-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mo-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mo-usage { flex: none; font-size: 11px; color: var(--s-muted); font-variant-numeric: tabular-nums; }
.mo-usage.dim { opacity: .5; }
.su-num { width: 90px; flex: none; }
.su-note { font-size: 11px; color: var(--s-warning); }
/* 流式开关（自研，避免引入新依赖） */
.su-switch { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
.su-switch input { display: none; }
.su-track { width: 38px; height: 20px; border-radius: 10px; background: var(--s-border); position: relative; transition: background .18s; flex: none; }
.su-track i { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: transform .18s; }
.su-track.on { background: var(--s-accent); }
.su-track.on i { transform: translateX(18px); }
.su-switch-text { font-size: 12px; color: var(--s-muted); }

/* ---------- 自研弹窗（角色卡片 / 测试对话）---------- */
.wb-mask { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; align-items: center; justify-content: center; z-index: 3000; }
.wb-dialog {
  width: min(560px, 92vw); max-height: 86vh; overflow: hidden;
  background: var(--s-surface); border: 1px solid var(--s-border);
  border-radius: 14px; display: flex; flex-direction: column;
}
.dlg-head { display: flex; align-items: center; justify-content: space-between; padding: 14px 16px; border-bottom: 1px solid var(--s-border); }
.dlg-head h3 { margin: 0; font-size: 15px; color: var(--txt); }
.dlg-close { width: 28px; height: 28px; border: none; background: transparent; color: var(--s-muted); border-radius: 6px; cursor: pointer; font-size: 18px; line-height: 1; display: inline-flex; align-items: center; justify-content: center; }
.dlg-close:hover { background: rgba(138,92,255,.14); color: var(--txt); }
.dlg-body { padding: 14px 16px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.dlg-foot { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 16px; border-top: 1px solid var(--s-border); }
.fl { display: flex; flex-direction: column; gap: 5px; }
.fl-label { font-size: 12px; color: var(--s-muted); }
.dlg-tip { font-size: 11px; color: var(--s-muted); line-height: 1.6; }
.rule-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.rule-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; background: var(--s-bg); border: 1px solid var(--s-border); border-radius: 8px; padding: 6px 8px; font-size: 12px; color: var(--txt); }
.rule-list .rl-text { flex: 1; min-width: 0; word-break: break-word; }
.rl-empty { color: var(--s-muted); justify-content: center; }
.rule-add { display: flex; gap: 6px; margin-top: 6px; }
.test-out { background: var(--s-bg); border: 1px solid var(--s-border); border-radius: 10px; padding: 10px; font-size: 12px; color: var(--txt); }
.test-out.bad { border-color: var(--s-danger); }
.to-row { display: flex; align-items: center; gap: 10px; margin-bottom: 5px; }
.to-dur { color: var(--s-muted); }
.to-content { white-space: pre-wrap; word-break: break-word; line-height: 1.6; margin-top: 6px; }
.to-err { color: var(--s-danger); word-break: break-word; line-height: 1.6; }
.tm-val { font-size: 12px; color: var(--txt); }

/* ---------- 浮层主题调色板（2026-09-28 修复「弹层不适配深浅色」） ----------
   根因：确认弹窗 / 技能市场 / MD 查看侧边栏 / 记忆面板四个浮层的模板都挂在
   .workbench 根元素之外（.workbench-pane 直下），继承不到 .workbench 上的
   --s-* 调色板 → var() 全部解析失败：背景透明、边框消失、深浅色都不对。
   修法：在四个浮层根（mask）上各自补一份调色板 —— 暗色为默认值，
   html.light 下整组重映射（与 .workbench 浅色块逐值一致，改色需两处同步）。 */
.cf-mask, .mk-mask, .mdv-mask, .mem-mask {
  --s-bg: #ffffff;
  --s-ink: #f5f5f5;
  --s-surface: #fafafa;
  --s-raised: #ffffff;
  --s-hover: #f0f0f0;
  --s-border: #e5e5e5;
  --s-border-sub: #f0f0f0;
  --s-border-strong: #d4d4d4;
  --s-muted: #737373;
  --s-subtle: #a3a3a3;
  --s-accent: #000000;
  --s-accent-2: #262626;
  --s-accent-text: #ffffff;
  --s-warn-text: #ffd78a;
  --s-proc-text: #a78bfa;
  --s-info-text: #a8b8ff;
  --s-green-text: #7ee3a8;
  --s-success: #3bd97f;
  --s-warning: #f5a623;
  --s-danger: #ff5f5f;
  --s-soft: rgba(255,255,255,.06);
  --s-soft-2: rgba(255,255,255,.03);
  --s-soft-3: rgba(255,255,255,.08);
}
html.light .cf-mask, html.light .mk-mask, html.light .mdv-mask, html.light .mem-mask {
  --s-bg: #fafafa;
  --s-ink: #f4f4f5;
  --s-surface: #ffffff;
  --s-raised: #fafafa;
  --s-hover: #f4f4f5;
  --s-border: #e4e4e7;
  --s-border-sub: #f4f4f5;
  --s-border-strong: #d4d4d8;
  --s-muted: #71717a;
  --s-subtle: #a1a1aa;
  --s-accent-text: #18181b;
  --s-warn-text: #92400e;
  --s-proc-text: #7c3aed;
  --s-info-text: #2563eb;
  --s-green-text: #16a34a;
  --s-soft: rgba(0,0,0,.04);
  --s-soft-2: rgba(0,0,0,.02);
  --s-soft-3: rgba(0,0,0,.06);
}

/* 创作确认弹窗（对标自由画布 aichat confirm 卡） */
.cf-mask { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; align-items: center; justify-content: center; z-index: 3200; }
.cf-dlg { width: min(520px, 92vw); max-height: 86vh; overflow: auto; background: var(--bg, #171717); border: 1px solid var(--s-border); border-radius: 16px; box-shadow: 0 24px 80px rgba(0,0,0,.55); color: var(--txt); }
.cf-head { display: flex; align-items: center; justify-content: space-between; padding: 14px 18px; border-bottom: 1px solid var(--s-border); }
.cf-title { font-size: 16px; font-weight: 700; }
.cf-body { padding: 16px 18px; display: flex; flex-direction: column; gap: 12px; }
.cf-row { display: flex; align-items: flex-start; gap: 10px; font-size: 13px; }
.cf-k { flex: 0 0 64px; color: var(--s-muted); padding-top: 2px; }
.cf-v { flex: 1; color: var(--txt); line-height: 1.6; word-break: break-word; }
.cf-chain .cf-v { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.cf-node { background: rgba(63,162,255,.15); color: var(--s-accent-text, #3fa2ff); border: 1px solid rgba(63,162,255,.35); border-radius: 999px; padding: 1px 9px; font-size: 12px; white-space: nowrap; }
.cf-arrow { color: var(--s-muted); }
.cf-prompt .cf-v { max-height: 140px; overflow: auto; white-space: pre-wrap; background: var(--s-bg); border: 1px solid var(--s-border); border-radius: 8px; padding: 8px; }
.cf-foot { display: flex; justify-content: flex-end; gap: 10px; padding: 14px 18px; border-top: 1px solid var(--s-border); }

/* ---------- 技能市场抽屉（Phase 4） ---------- */
.mk-mask { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; justify-content: flex-end; z-index: 3300; }
.mk-drawer { width: min(420px, 92vw); height: 100%; display: flex; flex-direction: column; background: var(--bg, #171717); border-left: 1px solid var(--s-border); box-shadow: -24px 0 80px rgba(0,0,0,.5); color: var(--txt); }
.mk-head { display: flex; align-items: center; gap: 10px; padding: 14px 18px; border-bottom: 1px solid var(--s-border); }
.mk-title { font-size: 16px; font-weight: 700; }
.mk-sub { flex: 1; font-size: 12px; color: var(--s-muted); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mk-loading, .mk-empty { padding: 24px 18px; color: var(--s-muted); text-align: center; }
.mk-body { flex: 1; overflow-y: auto; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; }
.mk-item { background: var(--s-raised); border: 1px solid var(--s-border-sub); border-radius: 12px; padding: 12px; transition: border-color .15s, opacity .15s; }
.mk-item.dim { opacity: .62; }
.mk-item.on { border-color: rgba(103,194,58,.5); background: rgba(103,194,58,.08); }
.mk-item-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.mk-name { font-size: 14px; font-weight: 600; }
.mk-desc { margin-top: 6px; font-size: 12.5px; color: var(--s-muted); line-height: 1.6; }
.mk-scope-note { margin-top: 6px; font-size: 11.5px; color: var(--s-warning); }

/* ---------- 成品 Markdown 查看侧边栏（2026-09-28） ----------
   要求（用户）：内置可折叠展开的侧边栏，展开/收窄都不影响原有页面长宽高，形态类似弹窗。
   实现：遮罩 + 右侧固定抽屉（position:fixed 脱离文档流 → 不参与父级布局，页面长宽高零变化）；
   「宽/窄」两档宽度（mdViewerWide），✕/点遮罩/Esc 关闭。不依赖任何外部 Markdown 库。 */
.mdv-mask {
  position: fixed; inset: 0; z-index: 3400;
  background: rgba(0, 0, 0, .5);
  display: flex; justify-content: flex-end;
  backdrop-filter: blur(2px);
}
.mdv-drawer {
  /* 默认窄档（未拖拽/未点 ⇔ 时）；拖拽或 ⇔ 后由内联 style 接管，上限 = 视口半屏 */
  width: min(520px, 46vw);
  height: 100%;
  display: flex; flex-direction: column;
  background: var(--s-surface);
  border-left: 1px solid var(--s-border);
  box-shadow: -24px 0 80px rgba(0, 0, 0, .55);
  color: var(--txt);
  transition: width .22s ease;
  position: relative;   /* 供左缘拖拽手柄定位 */
}
.mdv-drawer.dragging { transition: none; user-select: none; }
/* 左缘拖拽手柄：可视热区 10px（视觉线 2px 居中），hover/拖拽中高亮主题色 */
.mdv-resize {
  position: absolute; left: -5px; top: 0; bottom: 0; width: 10px;
  cursor: col-resize; touch-action: none; z-index: 2;
  user-select: none;
}
.mdv-resize::before {
  content: ""; position: absolute; left: 4px; top: 0; bottom: 0; width: 2px;
  background: transparent; transition: background .15s;
}
.mdv-resize:hover::before, .mdv-drawer.dragging .mdv-resize::before {
  background: var(--s-accent);
}

.mdv-head {
  flex: none; display: flex; align-items: center; gap: 8px;
  padding: 12px 14px; border-bottom: 1px solid var(--s-border);
  background: var(--s-raised);
}
.mdv-title { font-size: 14px; font-weight: 700; }
.mdv-oid {
  flex: 1; min-width: 0; font-size: 12px; color: var(--s-muted);
  font-family: ui-monospace, Menlo, Consolas, monospace;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.mdv-loading, .mdv-empty { padding: 28px 18px; color: var(--s-muted); text-align: center; font-size: 13px; }

.mdv-body {
  flex: 1 1 0; min-height: 0; overflow-y: auto; overscroll-behavior: contain;
  padding: 18px 22px 48px;
  font-size: 13.5px; line-height: 1.78;
  color: var(--txt);
  word-break: break-word;
}
.mdv-h1 { margin: 4px 0 14px; font-size: 20px; font-weight: 800; line-height: 1.35; }
.mdv-h2 {
  margin: 22px 0 10px; padding-bottom: 6px; font-size: 16px; font-weight: 700;
  border-bottom: 1px solid var(--s-border-sub);
}
.mdv-h3 { margin: 16px 0 8px; font-size: 14px; font-weight: 700; color: var(--txt); }
.mdv-p { margin: 7px 0; }
.mdv-li { margin: 4px 0 4px 6px; padding-left: 4px; }
.mdv-quote {
  margin: 8px 0; padding: 6px 12px;
  border-left: 3px solid var(--s-accent);
  background: var(--s-soft-2); border-radius: 0 8px 8px 0;
  color: var(--s-muted);
}
.mdv-hr { margin: 18px 0; border: 0; border-top: 1px solid var(--s-border-sub); }
.mdv-code {
  margin: 10px 0; padding: 10px 12px; border-radius: 10px;
  background: var(--s-ink, var(--s-bg)); border: 1px solid var(--s-border-sub);
  font-family: ui-monospace, Menlo, Consolas, monospace;
  font-size: 12.5px; line-height: 1.6; white-space: pre-wrap;
  overflow-x: auto; color: var(--s-green-text);
}
.mdv-body b { color: var(--txt); font-weight: 700; }
.mdv-body::-webkit-scrollbar { width: 10px; }
.mdv-body::-webkit-scrollbar-track { background: transparent; }
.mdv-body::-webkit-scrollbar-thumb {
  background: var(--s-border-strong); border-radius: 8px;
  border: 3px solid transparent; background-clip: content-box;
}
.mdv-body::-webkit-scrollbar-thumb:hover { background: var(--s-accent); background-clip: content-box; }

/* ---------- 右栏思考流 ---------- */
/* 【2026-09-10 三次修正】思考流滚动区与输入栏关系：
   .think-list 是中栏唯一滚动容器（flex:1 1 0 + overflow-y:auto），顶部 think-head
   与底部 wb-chat 输入栏固定不随内容滚动——新对话往下顶时，滚动发生在输入栏上沿
   以内的区域，输入栏永不被顶出视口（用户 2026-09-10 要求）。 */
.think-head { display: flex; align-items: center; justify-content: space-between; padding-bottom: 12px; border-bottom: 1px solid var(--s-border); flex: none; gap: 8px; }
.think-head { gap: 8px; }
.think-list .think-list{flex:1 1 0;min-height:120px;overflow-y:auto;padding:10px 4px 16px;position:relative;overscroll-behavior:contain}
.think-end { height: 1px; width: 100%; }
.follow-btn { flex: none; }
.think-head { gap: 8px; }
/* 折叠/展开统一入口样式：› 旋转 90° 表示展开，0° 表示折叠
   放大到 22×22 + 触摸高亮（hover/active 背景 + active scale .92 + focus-visible 焦点环） */
.th-caret, .nd-caret {
  width: 22px; height: 22px; flex-shrink: 0;
  border: none; background: transparent;
  border-radius: 6px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--s-muted); font-size: 16px; line-height: 22px;
  cursor: pointer;
  transition: background-color .15s, color .15s, transform .15s;
  transform: rotate(90deg);
}
.th-caret.collapsed, .nd-caret.collapsed { transform: rotate(0deg); }
.th-caret:hover, .nd-caret:hover { background: rgba(138, 92, 255, .14); color: var(--txt); }
.th-caret:active, .nd-caret:active { background: rgba(138, 92, 255, .24); transform: scale(.92) rotate(90deg); }
.th-caret.collapsed:active, .nd-caret.collapsed:active { transform: scale(.92) rotate(0deg); }
.th-caret:focus-visible, .nd-caret:focus-visible { outline: 2px solid var(--s-accent); outline-offset: 1px; }
.node-title { display: flex; align-items: center; gap: 4px; }
.think {
  background: var(--s-raised);
  border: 1px solid var(--s-border-sub);
  border-left: 3px solid transparent;
  border-radius: 10px;
  padding: 10px; margin-bottom: 10px;
  /* 整卡不再响应点击折叠（避免选中复制时误折叠），手势改为默认文本选择 */
  cursor: auto;
  transition: border-color .15s, background .15s;
}
.think:hover { border-color: var(--s-border); background: var(--s-hover); }
.think.fail { border-left-color: var(--s-danger); }
.think.t-工具 { border-left-color: var(--s-accent); }
.think.t-思考 { border-left-color: #a855f7; }
.think.t-输出 { border-left-color: var(--s-success); }
.think.t-缺失 { border-left-color: var(--s-warning); }
.think.t-用户 { border-left-color: #55aaff; }
.th { display: flex; gap: 7px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; }
.th-type {
  font-size: 10px; color: var(--txt);
  background: var(--s-soft-3); border-radius: 5px;
  padding: 2px 7px; font-weight: 600;
}
.th-time { font-size: 11px; color: var(--s-muted); }
.th-model { font-size: 10px; color: var(--s-muted); background: rgba(138,92,255,.12); padding: 1px 6px; border-radius: 5px; }
.th-dur { font-size: 11px; color: var(--s-muted); margin-left: auto; }
.th-tok { font-size: 10px; color: var(--s-green-text); background: rgba(59,217,127,.1); padding: 1px 6px; border-radius: 5px; }
.th-hit { font-size: 10px; color: var(--s-warn-text); background: rgba(245,166,35,.12); padding: 1px 6px; border-radius: 5px; }
.th-summary { font-size: 13px; color: var(--txt); line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
/* 流式传输实时预览（带 ▌ 闪烁光标） */
.th-live {
  display: flex; gap: 6px; align-items: flex-start;
  margin-top: 6px; padding: 8px 10px;
  background: var(--s-ink); border: 1px solid var(--s-border-sub);
  border-radius: 8px;
  font-size: 12px; line-height: 1.7; color: var(--txt);
  max-height: 200px; overflow-y: auto;
  white-space: pre-wrap; word-break: break-word;
}
.th-live-dot {
  display: inline-block; flex: none;
  width: 8px; height: 8px; border-radius: 50%; margin-top: 6px;
  background: var(--s-accent);
  animation: pulse 1.2s infinite;
}
.th-live-text { flex: 1; min-width: 0; }
.th-cursor {
  display: inline-block; flex: none;
  color: var(--s-accent); font-weight: 700;
  animation: blink 0.9s steps(1) infinite;
}
@keyframes blink { 0%,49% { opacity: 1; } 50%,100% { opacity: 0; } }
.th-full {
  color: var(--s-muted); font-size: 12px; line-height: 1.6;
  white-space: pre-wrap; word-break: break-word;
  margin: 8px 0 0; background: var(--s-ink); padding: 10px; border-radius: 8px;
  max-height: 340px; overflow: auto;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
/* ---- 思考流·AI 自由回答排版（2026-09-17「自由对话」）----
   用户诉求：工作台要能像聊天一样自由对话，成品卡只做「提示词单独整理」。
   故回答直接展示、提示词代码块可一键复制（对齐用户参考的聊天式排版）。 */
.th-answer { margin: 8px 0 0; }
.md-text p {
  margin: 0 0 5px; color: var(--txt); font-size: 13px; line-height: 1.78;
  white-space: pre-wrap; word-break: break-word;
}
.md-text p.md-gap { margin: 0; height: 6px; }
.md-text p.md-h {
  margin: 12px 0 6px; font-size: 14px; font-weight: 700;
  color: var(--txt);
}
.md-text p.md-label {
  margin: 10px 0 4px; font-size: 12px; font-weight: 700;
  color: var(--s-muted); letter-spacing: .3px;
}
.md-text p.md-li { padding-left: 16px; text-indent: -16px; }
.md-code {
  margin: 4px 0 12px; border: 1px solid rgba(255, 255, 255, .12);
  border-radius: 8px; overflow: hidden; background: var(--s-ink);
}
.md-code-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 4px 10px; font-size: 11px; color: var(--s-muted);
  background: rgba(255, 255, 255, .03); border-bottom: 1px solid rgba(255, 255, 255, .08);
}
.md-code-lang { font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace; }
.md-code-copy {
  border: 0; background: transparent; color: var(--s-muted);
  font-size: 11px; cursor: pointer; padding: 2px 4px; border-radius: 5px;
}
.md-code-copy:hover { color: var(--txt); background: rgba(255, 255, 255, .08); }
.md-code pre {
  margin: 0; padding: 10px; white-space: pre-wrap; word-break: break-word;
  font-size: 12.5px; line-height: 1.65; color: var(--txt);
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
/* 结构化数据（json 中间数据）：聊天流里默认折叠成一行小条，不刷屏 */
.md-json { margin: 8px 0 2px; }
.md-json-bar {
  display: flex; align-items: center; gap: 6px; width: 100%;
  border: 1px dashed var(--s-border); border-radius: 7px;
  background: rgba(255, 255, 255, .02); color: var(--s-muted);
  font-size: 12px; padding: 5px 10px; cursor: pointer; text-align: left;
}
.md-json-bar:hover { color: var(--txt); border-color: rgba(138, 92, 255, .45); }
.md-json-ico { font-size: 10px; }
.md-json-hint { margin-left: auto; font-size: 11px; opacity: .75; }
.md-json-body {
  margin: 6px 0 0; padding: 10px; border-radius: 7px;
  background: var(--s-ink); border: 1px solid rgba(255, 255, 255, .08);
  white-space: pre-wrap; word-break: break-word;
  font-size: 12px; line-height: 1.6; color: var(--s-muted); max-height: 320px; overflow-y: auto;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
.th-reasoning {
  margin: 8px 0 0; background: rgba(138, 92, 255, .08);
  border: 1px solid rgba(138, 92, 255, .25); border-radius: 8px; padding: 10px;
}
.th-reasoning .thr-title {
  font-size: 12px; font-weight: 600; color: var(--txt); margin-bottom: 6px;
}
.th-reasoning pre {
  margin: 0; white-space: pre-wrap; word-break: break-word;
  font-size: 12px; color: var(--txt); line-height: 1.6;
  max-height: 220px; overflow-y: auto;
  font-family: 'Cascadia Code', 'Fira Code', Consolas, monospace;
}
/* ---------- 思考流卡片化（对标编码助手输出布局，2026-09-10）----------
   状态图标 + 彩色类型徽章 + 耗时右侧对齐；流式卡片带呼吸边框；
   用户消息改为 QQ 聊天式右侧气泡；顶部「历史提问」下拉。 */
.th-ico { flex: none; font-size: 13px; line-height: 1; }
.think.t-工具 .th-ico { color: var(--txt); }
.think.t-思考 .th-ico { color: #c084fc; }
.think.t-输出 .th-ico { color: var(--s-success); }
/* 类型徽章按类型着色（工具紫 / 思考淡紫 / 输出绿 / 缺失橙） */
.th-type.tt-工具 { background: rgba(138, 92, 255, .18); color: var(--txt); }
.th-type.tt-思考 { background: rgba(168, 85, 247, .16); color: #c084fc; }
.th-type.tt-输出 { background: rgba(59, 217, 127, .12); color: var(--s-green-text); }
.th-type.tt-缺失 { background: rgba(245, 166, 35, .14); color: var(--s-warn-text); }
/* 【技能运行时】技能徽章与产物（对齐自由画布 output_artifacts，深浅主题通用） */
.think.t-技能 { border-left-color: var(--s-proc); }
.think.t-技能 .th-ico { color: var(--s-proc-text); }
.th-type.tt-技能 { background: rgba(109, 79, 224, .16); color: var(--s-proc-text); }

/* 技能卡片：本轮生效技能 + 落库产物（点产物看全文） */
.sk-card {
  margin-top: 8px; padding: 9px 11px;
  background: var(--s-ink); border: 1px solid var(--s-border-sub); border-radius: 8px;
  font-size: 12px; line-height: 1.7; color: var(--txt);
}
.sk-card .sk-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 3px; }
.sk-card .sk-row:first-child { margin-top: 0; }
.sk-label { flex: none; font-size: 11px; color: var(--s-muted); }
.sk-chip {
  background: rgba(109, 79, 224, .14); color: var(--s-proc-text);
  border-radius: 6px; padding: 2px 8px; font-weight: 600;
}
.sk-artifact {
  background: var(--s-soft); color: var(--txt);
  border: 1px solid var(--s-border-sub); border-radius: 6px; padding: 2px 8px;
  cursor: pointer; transition: border-color .15s, background .15s;
}
.sk-artifact:hover { border-color: var(--s-accent); background: var(--s-soft-2); }
.sk-raw { font-size: 11px; color: var(--s-muted); text-decoration: underline dotted; cursor: pointer; }

/* quick_actions 追问引导（官方 SSE 末事件，点一下直接追问） */
/* 【对齐官方 2026-09-28】quick_actions 桶：官方 `flex flex-wrap gap-1.5 mt-1.5 max-w-[85%]`
   （gap 6px / 上边距 10px / 最大宽度 85%）。 */
.qa-tip { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0 0 8px 4px; }
.qa-label { font-size: 11px; color: var(--s-muted); }
/* 官方 pill 真值（AiChat-DYtHmQuT.css / index-*.css）：
   padding:4px 12px;border-radius:20px;font-size:12px;font-weight:500;
   border:1px solid var(--stroke-regular);background:transparent;color:var(--text-secondary);
   hover → border-color:var(--text-secondary);color:var(--text-primary);background:var(--bg-light)
   primary → border:1.5px solid var(--text-primary);color:var(--text-primary);font-weight:600
   danger  → border-color:var(--status-error);color:var(--status-error) */
.qa-btn {
  padding: 4px 12px; border-radius: 20px; font-size: 12px; font-weight: 500; line-height: 1.35;
  border: 1px solid var(--s-border-sub); background: transparent; color: var(--s-muted);
  cursor: pointer; transition: all .15s;
  max-width: 320px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.qa-btn:hover { border-color: var(--s-accent); color: var(--txt); background: rgba(138, 92, 255, .12); }
.qa-btn.primary { border: 1.5px solid var(--s-accent); color: var(--txt); font-weight: 600; }
.qa-btn.primary:hover { background: rgba(138, 92, 255, .12); }
.qa-btn.danger { border-color: var(--s-danger, #ff5f5f); color: var(--s-danger, #ff5f5f); }
.qa-btn.danger:hover { background: rgba(255, 95, 95, .1); }

/* 【对齐官方 2026-09-28】文件落地位置说明（官方 local_server.py:4646 同类信息） */
.wb-landed {
  display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
  margin: 4px 0 2px; padding: 4px 8px; border-radius: 8px;
  background: var(--s-raised); border: 1px solid var(--s-border-sub);
  font-size: 11.5px; color: var(--txt);
}
.wb-landed-ico { flex: none; }
.wb-landed-txt b { color: var(--s-accent); font-weight: 600; word-break: break-all; }
.wb-landed-btn {
  flex: none; margin-left: auto; padding: 1px 8px; font-size: 11px; cursor: pointer;
  border: 1px solid var(--s-border-sub); border-radius: 999px;
  background: transparent; color: var(--s-accent);
}
.wb-landed-btn:hover { border-color: var(--s-accent); background: rgba(138, 92, 255, .12); }

/* 【对齐官方 2026-09-28】AI 偏差提示（官方 assistant_response_disclaimer） */
.wb-disclaimer {
  margin: 2px 0 0; padding: 2px 0 2px 8px;
  border-left: 2px solid var(--s-border-sub);
  color: var(--s-muted); font-size: 11px; line-height: 1.5;
  opacity: .85;
}

/* 技能产物查看浮层（轻量，不引入新依赖） */
.art-mask {
  position: fixed; inset: 0; background: rgba(0, 0, 0, .55);
  display: flex; align-items: center; justify-content: center; z-index: 3300; padding: 24px;
}
.art-dlg {
  width: min(680px, 92vw); max-height: 82vh; display: flex; flex-direction: column;
  background: var(--bg, #171717); border: 1px solid var(--s-border);
  border-radius: 14px; box-shadow: 0 24px 80px rgba(0, 0, 0, .55); color: var(--txt);
}
.art-head {
  display: flex; align-items: center; justify-content: space-between;
  padding: 13px 18px; border-bottom: 1px solid var(--s-border);
}
.art-title { font-size: 15px; font-weight: 700; }
.art-body { padding: 14px 18px 18px; overflow: auto; }
.art-body pre {
  margin: 0; font-size: 12.5px; line-height: 1.7; white-space: pre-wrap; word-break: break-word;
  background: var(--s-ink); border: 1px solid var(--s-border-sub); border-radius: 8px; padding: 12px;
}
html.light .art-mask { background: rgba(0, 0, 0, .35); }
/* 流式进行中的卡片：紫色呼吸边框 + 「⟳ 生成中」徽标 */
.think.live { border-color: rgba(138, 92, 255, .55); animation: livePulse 1.6s ease-in-out infinite; }
.th-live-badge { color: var(--txt); font-weight: 600; }
@keyframes livePulse {
  0%, 100% { border-color: rgba(138, 92, 255, .25); }
  50% { border-color: rgba(138, 92, 255, .75); }
}
/* ---------- 用户消息：QQ 聊天式右侧气泡 ---------- */
.user-bubble {
  margin: 6px 0 10px auto;
  width: fit-content;
  max-width: 70%;
  background: var(--s-accent);
  color: var(--s-accent-text);
  border: none;
  border-radius: 18px 18px 4px 18px;
  padding: 10px 14px;
  cursor: pointer;
  box-shadow: 0 2px 8px rgba(0,0,0,.08);
  transition: all .15s;
}
.user-bubble:hover { transform: translateY(-1px); box-shadow: 0 4px 12px rgba(0,0,0,.12); }
.ub-text .ub-text{font-size:13px;line-height:1.6;white-space:pre-wrap;word-break:break-word}
.ub-meta .ub-meta{margin-top:3px;font-size:10px;color:var(--s-muted, #999);text-align:right;font-variant-numeric:tabular-nums}
/* ---------- 顶部「历史提问」下拉 ---------- */
.hist-wrap { position: relative; flex: none; }
.hist-wrap .wb-btn.on { border-color: var(--s-accent); color: var(--txt); }
.hist-n { color: var(--txt); font-variant-numeric: tabular-nums; font-weight: 600; }
.hist-panel .hist-panel{position:absolute;top:calc(100% + 6px);right:0;width:320px;max-height:420px;overflow-y:auto;background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;box-shadow:0 10px 32px #00000073;padding:6px;z-index:2600;display:flex;flex-direction:column;gap:2px}
.hist-title .hist-title{font-size:12px;font-weight:600;color:var(--txt);padding:6px 8px 8px;border-bottom:1px solid var(--s-border);margin-bottom:4px;position:sticky;top:0;background:var(--s-surface)}
.hist-empty .hist-empty{font-size:12px;color:var(--s-muted);text-align:center;padding:18px 0}
.hist-item .hist-item{border:none;background:transparent;text-align:left;color:var(--txt);font-size:12px;line-height:1.5;padding:7px 9px;border-radius:8px;cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;transition:background .15s}
.hist-item:hover .hist-item:hover{background:var(--s-soft)}
.hist-item:hover .hist-item:hover{background:var(--s-soft)}
/* ============ 滚动体验优化（2026-09-10）============
   依据：CSS Scroll Snap(MDN 2026) + overscroll-behavior 防链穿透 + 细滚动条。
   解决：① 两侧/思考流滚动相互穿透导致卡顿  ② 滚到顶部无吸附感
        ③ 原生宽灰滚动条与暗色主题违和。 */
/* 1) 所有内部滚动容器：细滚动条(Firefox) + 阻断滚动链穿透(防子滚带动父) */
.wb-left, .wb-right, .wb-center, .think-list,
.th-live, .th-full, .th-reasoning pre, .dlg-body, .wb-canvas, .lib-groups {
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, .22) transparent;
  overscroll-behavior: contain;
}
/* 2) WebKit 细滚动条（暗色半透明） */
.wb-left::-webkit-scrollbar, .wb-right::-webkit-scrollbar, .wb-center::-webkit-scrollbar,
.think-list::-webkit-scrollbar, .th-live::-webkit-scrollbar, .th-full::-webkit-scrollbar,
.th-reasoning pre::-webkit-scrollbar, .dlg-body::-webkit-scrollbar,
.wb-canvas::-webkit-scrollbar, .lib-groups::-webkit-scrollbar {
  width: 8px; height: 8px;
}
.wb-left::-webkit-scrollbar-thumb, .wb-right::-webkit-scrollbar-thumb, .wb-center::-webkit-scrollbar-thumb,
.think-list::-webkit-scrollbar-thumb, .th-live::-webkit-scrollbar-thumb, .th-full::-webkit-scrollbar-thumb,
.th-reasoning pre::-webkit-scrollbar-thumb, .dlg-body::-webkit-scrollbar-thumb,
.wb-canvas::-webkit-scrollbar-thumb, .lib-groups::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, .22); border-radius: 4px;
}
.wb-left::-webkit-scrollbar-thumb:hover, .wb-right::-webkit-scrollbar-thumb:hover,
.wb-center::-webkit-scrollbar-thumb:hover, .think-list::-webkit-scrollbar-thumb:hover,
.th-live::-webkit-scrollbar-thumb:hover, .th-full::-webkit-scrollbar-thumb:hover,
.th-reasoning pre::-webkit-scrollbar-thumb:hover, .dlg-body::-webkit-scrollbar-thumb:hover,
.wb-canvas::-webkit-scrollbar-thumb:hover, .lib-groups::-webkit-scrollbar-thumb:hover {
  background: rgba(255, 255, 255, .36);
}
.wb-left::-webkit-scrollbar-track, .wb-right::-webkit-scrollbar-track, .wb-center::-webkit-scrollbar-track,
.think-list::-webkit-scrollbar-track, .th-live::-webkit-scrollbar-track, .th-full::-webkit-scrollbar-track,
.th-reasoning pre::-webkit-scrollbar-track, .dlg-body::-webkit-scrollbar-track,
.wb-canvas::-webkit-scrollbar-track, .lib-groups::-webkit-scrollbar-track {
  background: transparent;
}
/* 3) 吸附：只给两侧栏卡片加 proximity 吸附；思考流本身滚轮会频繁经过长卡片边界，
   加 snap 反而有「顿挫感」，故去掉。流式自动跟随与手动滚动均不再受 snap 影响。 */
/* 两侧栏卡片温和吸附 */
.wb-left, .wb-right { scroll-snap-type: y proximity; }
.wb-card .wb-card{background:var(--s-raised);border:1px solid var(--s-border-sub);border-radius:10px;padding:12px}
.wb-card:last-child { scroll-snap-align: none; }
/* 4) 人性化焦点反馈：键盘导航环 + 鼠标点输入框高亮边框 */
.wb-btn:focus-visible, .wb-input:focus-visible, .wb-select:focus-visible,
.wb-title:focus-visible, .th-caret:focus-visible, .tg-caret:focus-visible,
.chip-x:focus-visible {
  outline: 2px solid var(--s-accent); outline-offset: 2px;
}
.wb-input:focus:not(:focus-visible), .wb-select:focus:not(:focus-visible),
.wb-title:focus:not(:focus-visible) {
  outline: none; border-color: var(--s-accent);
}

/* ---------- 会话库抽屉 ---------- */
.wb-lib-mask { position: fixed; inset: 0; background: rgba(0,0,0,.55); z-index: 50; display: flex; justify-content: flex-end; }
.wb-lib {
  width: 360px; max-width: 90vw;
  background: var(--s-surface); height: 100%;
  border-left: 1px solid var(--s-border);
  display: flex; flex-direction: column;
}
.lib-head { display: flex; align-items: center; gap: 10px; padding: 14px; border-bottom: 1px solid var(--s-border); }
.lib-head h3 { margin: 0; flex: 1; color: var(--txt); font-size: 16px; }
.lib-search {
  background: var(--s-bg); border: 1px solid var(--s-border); color: var(--txt);
  border-radius: 8px; padding: 7px 10px; flex: 1; font-size: 13px; outline: none;
}
.lib-search:focus { border-color: var(--s-accent); }
.lib-groups { overflow-y: auto; padding: 10px; }
.lib-glabel { font-size: 12px; color: var(--s-muted); margin: 8px 4px 6px; font-weight: 600; }
.lib-item {
  background: var(--s-raised); border: 1px solid var(--s-border-sub); border-radius: 10px;
  padding: 10px 12px; margin-bottom: 8px;
  cursor: pointer; position: relative;
  transition: border-color .15s;
}
.lib-item:hover { border-color: var(--s-border); }
.lib-item.active { border-color: var(--s-accent); background: rgba(138,92,255,.08); }
.li-title { color: var(--txt); font-size: 13px; font-weight: 600; }
.li-meta { display: flex; gap: 8px; align-items: center; margin-top: 4px; }
.li-status { font-size: 10px; padding: 2px 8px; border-radius: 999px; background: var(--s-bg); color: var(--s-muted); border: 1px solid var(--s-border-sub); }
.li-time { font-size: 11px; color: var(--s-muted); }
.li-menu { position: absolute; top: 8px; right: 8px; display: none; gap: 5px; }
.lib-item:hover .li-menu { display: flex; }
.li-menu button { background: var(--s-bg); border: 1px solid var(--s-border); color: var(--txt); border-radius: 6px; padding: 3px 6px; cursor: pointer; font-size: 11px; }

.slide-enter-active, .slide-leave-active { transition: transform .2s; }
.slide-enter-from, .slide-leave-to { transform: translateX(100%); }

@media (max-width: 1100px) {
  .wb-body { grid-template-columns: 1fr; }
  .wb-left, .wb-right { display: none; }
}

/* ---------- 浅色主题（html.light）：仅重映射局部调色板，结构样式不变 ---------- */
html.light .workbench {
  --s-bg: #fafafa;
  --s-ink: #f4f4f5;
  --s-surface: #ffffff;
  --s-raised: #fafafa;
  --s-hover: #f4f4f5;
  --s-border: #e4e4e7;
  --s-border-sub: #f4f4f5;
  --s-border-strong: #d4d4d8;
  --s-muted: #71717a;
  --s-subtle: #a1a1aa;
  --s-accent-text: #18181b;
  --s-warn-text: #92400e;
  --s-proc-text: #7c3aed;
  --s-info-text: #2563eb;
  --s-green-text: #16a34a;
  --s-soft: rgba(0,0,0,.04);
  --s-soft-2: rgba(0,0,0,.02);
  --s-soft-3: rgba(0,0,0,.06);
}


/* ============================================================
   WorkBuddy 对齐 · 顶部栏新样式
   ============================================================ */
.wb-top {
  padding: 0 12px;
  height: 44px;
  gap: 6px;
  background: var(--s-surface);
  border-bottom: 1px solid var(--s-border);
  flex-wrap: nowrap;
}
.wb-icon-btn {display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;background:transparent;color:var(--s-muted);border:none;border-radius:6px;cursor:pointer;transition:background .12s,color .12s;flex-shrink:0}
.wb-icon-btn:hover .wb-icon-btn:hover{background:var(--s-soft);color:var(--txt)}
.wb-icon-btn:hover .wb-icon-btn:hover{background:var(--s-soft);color:var(--txt)}
.wb-icon-btn.on { background: var(--s-hover); color: var(--txt); }
.wb-icon-btn.stop:hover { background: rgba(255,95,95,.15); color: #ff8a8a; }
.wb-top-divider {
  width: 1px; height: 20px;
  background: var(--s-border);
  margin: 0 4px;
  flex-shrink: 0;
}
.wb-top-spacer { flex: 1; min-width: 8px; }
.wb-title-bar {
  background: transparent;
  border: none;
  color: var(--txt);
  font-size: 13px; font-weight: 600;
  padding: 4px 8px;
  outline: none;
  min-width: 120px; max-width: 240px;
  border-radius: 6px;
  transition: background .12s;
}
.wb-title-bar:hover { background: var(--s-soft-2); }
.wb-title-bar:focus { background: var(--s-soft); }
.wb-env {
  background: var(--s-soft);
  border: 1px solid var(--s-border);
  color: var(--s-muted);
  font-size: 11px; font-weight: 500;
  padding: 3px 10px;
  border-radius: 6px;
  cursor: pointer;
  white-space: nowrap;
}
.wb-mini { width: auto !important; min-width: 80px; }
.wb-mini .el-input__inner { font-size: 12px; padding: 3px 8px; height: 28px; }
.wb-status-dot {
  width: 8px; height: 8px;
  border-radius: 50%;
  background: #3bd97f;
  box-shadow: 0 0 6px rgba(59,217,127,.6);
  animation: wbPulse 1.2s ease-in-out infinite;
}
.wb-status-dot.live { background: #f5a623; box-shadow: 0 0 6px rgba(245,166,35,.6); }
@keyframes wbPulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .6; transform: scale(.85); }
}


/* ============================================================
   WorkBuddy 对齐 · 右栏 Results Panel tabs
   ============================================================ */
.wb-right { transition: width .2s, transform .2s; }
.wb-right.collapsed { display: none; }
.rb-tabs {
  display: flex; gap: 0;
  border-bottom: 1px solid var(--s-border);
  padding: 0 8px;
  flex-shrink: 0;
}
.rb-tab {
  background: transparent;
  border: none;
  color: var(--s-muted);
  font-size: 12px; font-weight: 500;
  padding: 10px 12px;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  transition: color .12s, border-color .12s;
}
.rb-tab:hover { color: var(--txt); }
.rb-tab.active {
  color: var(--txt);
  border-bottom-color: var(--s-accent);
}
.rb-pane { flex: 1; overflow-y: auto; min-height: 0; }
.rb-empty {
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  padding: 40px 20px; text-align: center; color: var(--s-subtle);
}
.rb-empty .big { font-size: 36px; margin-bottom: 12px; opacity: .5; }
.rb-empty p { margin: 4px 0; font-size: 12px; }
.rb-empty .sub { font-size: 11px; opacity: .6; }


/* ============================================================
   WorkBuddy 对齐 · 底部 composer
   ============================================================ */
.chat-box {
  border-radius: 24px;
  background: var(--s-raised);
  border: 1px solid var(--s-border);
  padding: 20px 20px 56px;
  box-shadow: 0 4px 24px -4px rgba(0,0,0,.08), 0 1px 4px rgba(0,0,0,.04);
  min-height: 96px;
  transition: all .2s ease;
}
.chat-box:focus-within {
  border-color: var(--s-border-strong);
  box-shadow: 0 8px 32px -8px rgba(0,0,0,.12), 0 2px 8px rgba(0,0,0,.06);
}
.chat-area .chat-area{display:block;width:100%;min-height:56px;max-height:220px;background:transparent;border:0;color:var(--txt);font-size:14px;line-height:1.6;resize:none;outline:none;padding:0;white-space:pre-wrap;word-break:break-word;overflow-y:auto;font-family:inherit}
.chat-send .chat-send{position:absolute;right:12px;bottom:12px;width:36px;height:36px;padding:0;border-radius:50%;border:none;background:var(--s-hover);color:var(--s-muted);font-size:16px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;transition:background .15s,color .15s}
.chat-send:hover:not(:disabled) { background: var(--s-accent); color: var(--s-accent-text); }
.chat-send:disabled { opacity: 0.5; cursor: not-allowed; }
.chat-send.warn { background: var(--s-warning); color: #fff; }

/* ============================================================
   WorkBuddy 风格欢迎页（真实 computed style 对齐）
   ============================================================ */
.wb-home {display:flex;flex-direction:column;align-items:center;justify-content:center;flex:1;padding:40px 24px;gap:20px;width:100%;max-width:800px;margin:0 auto}
.wb-home-title {font-size:30px;font-weight:600;line-height:1.4;color:var(--txt);margin:0;white-space:nowrap}
.wb-home-tabs {display:flex;gap:4px}
.wb-home-pill {height:32px;padding:0 16px;border-radius:100px;font-size:14px;font-weight:600;display:inline-flex;align-items:center;gap:4px;cursor:pointer;border:none;background:transparent;color:var(--s-muted);white-space:nowrap}
.wb-home-pill.active {background:var(--s-accent);color:var(--s-accent-text)}
.wb-home-pill:hover .wb-home-pill:hover{background:var(--s-hover)}
.wb-home-pill:hover .wb-home-pill:hover{background:var(--s-hover)}
.wb-home-pill.active {
  background: var(--s-accent); color: var(--s-accent-text);
  font-weight: 600;
}
.wb-home-chips {display:flex;flex-wrap:wrap;justify-content:center;gap:8px;max-width:600px}
.wb-chip {height:32px;padding:0 12px;border-radius:100px;font-size:14px;display:inline-flex;align-items:center;gap:4px;background:var(--s-raised);color:var(--txt);border:1px solid var(--s-border);cursor:pointer;white-space:nowrap;box-shadow:#00000005 0 12px 32px -8px}
.wb-chip:hover .wb-chip:hover{background:var(--s-hover);border-color:var(--s-border-strong)}

/* ============================================================
   WorkBuddy 对齐 · 消息进入动画（上滑 8px + 淡入）
   ============================================================ */
.user-bubble, .ai-card, .think-round, .wb-empty {
  animation: wb-slide-up .18s ease-out both;
}
@keyframes wb-slide-up {
  0% { opacity: 0; transform: translateY(8px); }
  100% { opacity: 1; transform: translateY(0); }
}
/* 弹窗 pop-in */
.wb-modal, .mem-dlg, .sk-pop {
  animation: wb-pop-in .14s ease-out both;
}
@keyframes wb-pop-in {
  0% { opacity: 0; transform: scale(.96) translateY(-4px); }
  100% { opacity: 1; transform: scale(1) translateY(0); }
}
/* 底部免责声明 */
.wb-disclaimer {
  text-align: center; font-size: 11px; color: var(--s-muted);
  padding: 0; flex: none;
}
/* AI 回复操作栏 */
.ai-action-bar { display: flex; gap: 6px; margin-top: 8px; }
.ai-action-btn {
  padding: 4px 10px; border-radius: 6px; border: 1px solid var(--s-border);
  background: transparent; color: var(--s-muted); font-size: 12px;
  cursor: pointer; transition: all .15s;
}
.ai-action-btn:hover { background: var(--s-hover); color: var(--txt); }
/* WorkBuddy 机器人头像装饰 */
.wb-buddy {position:absolute;right:20px;top:-40px;width:80px;height:80px;pointer-events:none;filter:drop-shadow(0 4px 12px rgba(0,0,0,.15));z-index:2}
.wb-chat .wb-chat{background:var(--s-surface);border:1px solid var(--s-border);border-radius:12px;padding:12px;flex:none;width:100%;max-width:768px;margin:0 auto;position:relative}
/* 输入框模型选择 */
.chat-model-select {
  position: absolute; right: 8px; bottom: 0;
  padding: 0 0; border: none; background: var(--s-hover);
  color: var(--s-muted); font-size: 2px; cursor: pointer;
  display: inline-flex; align-items: center; gap: 0;
  border-radius: 100px;
  transition: all .15s;
}
.chat-model-select:hover { color: var(--txt); background: var(--s-border); }
/* AI 回复头部：名字+状态 */
.ai-header { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.ai-name .ai-name{font-size:13px;font-weight:600;color:var(--txt, #333)}
.ai-status .ai-status{font-size:12px;color:var(--s-muted, #999)}
/* 滚动到底部浮动按钮 */
.scroll-to-bottom .scroll-to-bottom{position:absolute;right:20px;bottom:100px;width:36px;height:36px;border-radius:50%;border:1px solid var(--s-border);background:var(--s-raised);box-shadow:0 2px 8px #0000001a;font-size:16px;color:var(--s-muted);cursor:pointer;z-index:5;display:flex;align-items:center;justify-content:center;transition:background .15s,color .15s}
.scroll-to-bottom:hover .scroll-to-bottom:hover{background:var(--s-hover);color:var(--txt)}
</style>
