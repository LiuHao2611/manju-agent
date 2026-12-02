<template>
  <!--
    QQ 任务中心（2026-09-11 视觉重构）
    ------------------------------------------------------------------
    主项目的远程控制台：监控 / 任务下发 / 任务查看 / 任务排队 / 结果预览。

    数据来源两处，前端合并渲染：
      · bridge 8080 /api/qq/queue  —— QQ 侧队列（含「还没提交到平台」的排队任务）
      · 主项目 7788 /t2i/tasks     —— 已入 image_tasks 的任务（含结果图）
    「排队中」只在 bridge 侧可见，这是本面板区别于文生图历史页的核心价值。

    设计参考：
      · dix8/QQBot（AGPL-3.0，仅借鉴布局理念，未复制源码）
      · Colorlib / AdminLTE 2026 暗色 Dashboard 设计原则
      · 本项目 TaskCenter.vue 的玻璃态卡片与状态徽章语言
  -->
  <!-- Element Plus 弹层层级（2026-09-13）：本组件自研遮罩 z-index 3000~3300，而 Element Plus
       弹层默认基准 2000 → 弹窗内的 el-select / el-date-picker 下拉浮层会被遮罩盖住、选项点不到。
       用官方 ConfigProvider 抬高「本组件树内」的弹层基准（只影响任务中心，不动全局设置）。 -->
  <el-config-provider :z-index="4000">
  <div class="qq-tc">
    <!-- ===== 页头 ===== -->
    <div class="qtc-head">
      <div>
        <h1 class="qtc-title">QQ 任务中心</h1>
      </div>
    </div>

    <!-- ===== 顶部监控卡（保留原选择器：.tc-dash .tc-card .tc-card-val .tc-card-key） ===== -->
    <div class="tc-dash">
      <div class="tc-card" :class="{ warn: !queueAlive }">
        <span class="tc-card-ico">{{ queueAlive ? '🟢' : '🔴' }}</span>
        <span class="tc-card-val">{{ queueAlive ? '正常' : '停止' }}</span>
        <span class="tc-card-key">队列消费者</span>
      </div>
      <div class="tc-card">
        <span class="tc-card-ico">⏳</span>
        <span class="tc-card-val">{{ snap.queued_count || 0 }}</span>
        <span class="tc-card-key">排队中</span>
      </div>
      <div class="tc-card" :class="{ on: snap.running_count }">
        <span class="tc-card-ico">⚡</span>
        <span class="tc-card-val">{{ snap.running_count || 0 }}</span>
        <span class="tc-card-key">运行中</span>
      </div>
      <div class="tc-card">
        <span class="tc-card-ico">▢</span>
        <span class="tc-card-val">{{ snap.max || 20 }}</span>
        <span class="tc-card-key">队列上限</span>
      </div>
      <div class="tc-card">
        <span class="tc-card-ico">✓</span>
        <span class="tc-card-val ok">{{ doneCount }}</span>
        <span class="tc-card-key">已完成</span>
      </div>
      <div class="tc-card">
        <span class="tc-card-ico">✕</span>
        <span class="tc-card-val bad">{{ failedCount }}</span>
        <span class="tc-card-key">失败</span>
      </div>
      <button class="qq-btn svc tc-refresh" :disabled="loading" @click="refresh" title="刷新">
        ⟳
      </button>
    </div>

    <div v-if="error" class="tc-err">{{ error }}</div>

    <!-- ===== 任务计划（批量下发）===== -->
    <section class="tc-plan">
      <div class="tc-plan-head">
        <span class="tc-plan-title">📋 任务计划（批量下发）</span>
        <span class="tc-plan-hint">计划内任务由队列依次执行；放大计划固定走本地 ComfyUI</span>
      </div>

      <div class="tc-plan-row">
        <span class="tc-plan-kind">
          <label class="tc-radio" :class="{ on: planKind === 't2i' }">
            <input type="radio" value="t2i" v-model="planKind" /> 生图计划
          </label>
          <label class="tc-radio" :class="{ on: planKind === 'upscale' }">
            <input type="radio" value="upscale" v-model="planKind" /> 图片批量放大
          </label>
        </span>

        <template v-if="planKind === 't2i'">
          <button class="qq-btn tc-plan-file" @click="openPlanImportWizard">
            <span class="tc-plan-file-name">{{ planFile ? '📄 ' + planFile.name : '📂 导入计划' }}</span>
          </button>

          <div class="tc-plan-channels">
            <label class="tc-radio" :class="{ on: planChannel === 'local' }">
              <input type="radio" value="local" v-model="planChannel" /> 本地 ComfyUI
            </label>
            <label class="tc-radio" :class="{ on: planChannel === 'online' }">
              <input type="radio" value="online" v-model="planChannel" /> 在线云端
            </label>
          </div>

          <!-- 生图模板（2026-09-13 新增）：与「图片批量放大」的放大模板对齐。
               只有本地通道有模板概念（在线云端无模板），因此仅 local 时显示。 -->
          <label v-if="planChannel === 'local'" class="tc-field tc-up-scale">
            <span>生图模板</span>
            <el-select v-model="t2iTemplateId" class="qq-select tc-el-sel" popper-class="qq-select-dropdown"
                       title="本计划所有条目用该工作流出图；默认=用后端设置里的 QQ 默认模板"
                       placeholder="模板：默认（后端 QQ 默认模板）">
              <el-option label="模板：默认（后端 QQ 默认模板）" value="" />
              <el-option v-for="t in t2iTplOptions" :key="t.id" :label="t.name" :value="t.id" />
            </el-select>
            <span v-if="!t2iTplOptions.length" class="tc-tpl-empty">
              未取到可用文生图模板（检查主项目 7788 的模板库）
            </span>
          </label>
        </template>

        <template v-else>
          <button class="qq-btn tc-plan-file" @click="openPicker">
            <span class="tc-plan-file-name">{{ upPlanItems.length
              ? ('🖼️ 已选 ' + upPlanItems.length + ' 张 · 点此修改')
              : '🖼️ 从历史选择要放大的图片…' }}</span>
          </button>
          <label class="tc-field tc-up-scale">
            <span>放大倍数</span>
            <el-select v-model="upScale" class="qq-select tc-el-sel" popper-class="qq-select-dropdown">
              <el-option :value="2" label="2× 高清" />
              <el-option :value="4" label="4× 超清（慢）" />
            </el-select>
          </label>
          <label class="tc-field tc-up-scale">
            <span>放大模板</span>
            <el-select v-model="upTemplateId" class="qq-select tc-el-sel" popper-class="qq-select-dropdown"
                       title="模板放大走该工作流；默认用主项目内置放大模型（4x-UltraSharp/RealESRGAN 自动选择）"
                       placeholder="模板：默认（内置放大模型）">
              <el-option label="模板：默认（内置放大模型）" value="" />
              <el-option v-for="t in upTemplates" :key="t.id" :label="t.name" :value="t.id" />
            </el-select>
          </label>
        </template>

        <button class="qq-btn primary tc-plan-go" :disabled="planRunning || !planCount"
                @click="runPlan" title="开始执行计划">
          {{ planRunning ? '⏳' : '▶' }}
        </button>
        <button class="qq-btn tc-plan-save" :disabled="planSaving || (!planText && !upPlanItems.length)"
                @click="doPlanSave" title="存为计划">
          {{ planSaving ? '⏳' : '💾' }}
        </button>
      </div>

      <div v-if="planParseError" class="tc-plan-err">{{ planParseError }}</div>

      <!-- 2026-09-22：t2i 计划条目预览已移入「导入 / 导出计划」弹窗（弹窗里展示了，主面板不再重复展示） -->
      <!-- 放大计划预览：缩略图网格 -->
      <div v-if="planKind === 'upscale' && upPlanItems.length" class="tc-plan-preview">
        <div class="tc-plan-prev-head">
          预览 {{ upPlanItems.length }} 张 · 统一 {{ upScale }}× ·
          {{ upTemplateId ? ('模板 ' + (upTemplates.find(t => t.id === upTemplateId)?.name || upTemplateId)) : '默认内置放大模型' }} ·
          本地 ComfyUI 依次放大
          <button class="qq-btn sm ghost tc-up-clear" @click="upPlanItems = []">清空</button>
        </div>
        <div class="tc-up-list">
          <div v-for="(it, i) in upPlanItems" :key="it.key" class="tc-up-item">
            <img :src="it.url" loading="lazy" alt="" />
            <span class="tc-up-idx">{{ i + 1 }}</span>
            <span class="tc-up-name" :title="it.prompt">{{ it.name }}</span>
            <span class="tc-up-meta">{{ it.w ? it.w + '×' + it.h : '' }}{{ it.size ? ' · ' + fmtSize(it.size) : '' }}</span>
            <button class="qq-btn tc-up-del" title="移除" @click="upPlanItems.splice(i, 1)">✕</button>
          </div>
        </div>
      </div>

      <div v-if="planMsg" class="tc-plan-msg" :class="{ bad: planBad }">{{ planMsg }}</div>
    </section>

    <!-- ===== 主体：左队列 / 右详情 ===== -->
    <div class="tc-body">
      <!-- 左：队列视图 -->
      <section class="tc-col tc-queue">
        <header class="tc-col-head">
          <span class="tc-col-title">队列</span>
          <span class="tc-tabs">
            <button v-for="t in TABS" :key="t.key" :class="{ on: view === t.key }" @click="view = t.key">
              {{ t.label }} <b class="cnt">{{ tabCounts[t.key] }}</b>
            </button>
          </span>
        </header>

        <div class="tc-list">
          <!-- 统一计划卡片：草稿 + 5 状态页签共用同一套结构与交互 -->
          <div class="tc-plan-sec">
            <div class="tc-plan-sec-head">
              <span>{{ TAB_META[view].title }}<b class="tc-badge" v-if="view === 'plans'">{{ plans.length }}</b></span>
              <span class="tc-plan-sec-sub">{{ TAB_META[view].sub }}</span>
            </div>

            <div v-if="!cards.length" class="tc-empty sm">
              <div class="tc-empty-ico">{{ TAB_META[view].ico }}</div>
              <div>{{ TAB_META[view].empty }}</div>
            </div>

            <div v-for="c in cards" :key="c.key" class="tc-plan-card" :class="[c.kind, c.stateCls, { on: openKey === c.key }]">
              <!-- 卡片头：展开箭头 + 名称 + 通道 + 计数/进度 + 状态（点整行展开/收起） -->
              <div class="tc-pc-head" @click="toggleCard(c)">
                <span class="tc-pc-arrow" :class="{ open: openKey === c.key }">▶</span>
                <span class="tc-pc-name" :title="c.title">{{ c.title }}</span>
                <span class="tc-pc-chan" :class="{ on: c.channel === 'online' }">{{ c.channel === 'online' ? '在线' : '本地' }}</span>
                <template v-if="c.showProgress">
                  <span class="tc-pc-prog">{{ c.done }}/{{ c.total }} · {{ c.progress }}%
                    <b v-if="c.failed" class="tc-pc-failed">{{ c.failed }}失败</b></span>
                  <span class="tc-pc-bar"><span class="tc-pc-bar-fill" :style="{ width: c.progress + '%' }"></span></span>
                </template>
                <span v-else class="tc-pc-count">{{ c.count }} 条</span>
                <span class="tc-pc-state" :class="c.stateCls">{{ c.stateLabel }}</span>
              </div>

              <!-- 通用元信息行（模板 / 预计时长） -->
              <div v-if="c.meta" class="tc-pc-meta">{{ c.meta }}</div>
              <!-- 通用日期行 -->
              <div v-if="c.dates && c.dates.length" class="tc-pc-dates">
                <span v-for="d in c.dates" :key="d.k"><i>{{ d.k }}</i>{{ d.v }}</span>
                <span v-if="c.tail" class="tc-pc-tail">{{ c.tail }}</span>
              </div>

              <!-- 卡片操作区（按状态/类型显隐，统一按钮样式） -->
              <div v-if="c.actions && c.actions.length" class="tc-pc-ops">
                <button v-for="a in c.actions" :key="a.label" class="qq-btn sm" :class="a.cls"
                        @click.stop="a.fn">{{ a.label }}</button>
              </div>

              <!-- 统一展开明细：草稿子计划 + 批次明细共用一套列表（成功条目展示结果图） -->
              <div v-if="openKey === c.key" class="tc-pc-detail">
                <div class="tc-pc-detail-head">
                  <span>明细（{{ detailList.length }} 条）</span>
                  <button v-if="detailKind === 'draft'" class="qq-btn sm primary" @click.stop="doPlanRun(currentDraftId)">下发</button>
                </div>
                <div v-if="detailError" class="tc-pc-detail-loading bad">
                  ⚠️ {{ detailError }}
                  <button class="qq-btn sm" @click.stop="retryOpenDetail">重试</button>
                </div>
                <div v-else-if="detailLoading" class="tc-pc-detail-loading">加载中…</div>
                <div v-else-if="!detailList.length" class="tc-pc-detail-loading">（暂无明细）</div>
                <div v-else class="tc-pc-detail-list">
                  <div v-for="it in detailList" :key="it.key" class="tc-pc-line" :class="[it.stateCls, { sel: isLineSelected(it) }]"
                       @click="it.kind === 'batch' ? select(it.raw) : selectSubPlan(it.raw)">
                    <span class="tc-pc-idx">{{ it.index }}</span>
                    <span class="tc-pc-prompt" :title="it.prompt">{{ it.prompt }}</span>
                    <span class="tc-pc-size">{{ it.size }}</span>
                    <span class="tc-pc-st" :class="it.stateCls">{{ it.stateLabel }}</span>
                    <span class="tc-pc-time">{{ it.time }}</span>
                    <span v-if="it.images && it.images.length" class="tc-pc-imgs">
                      <img v-for="(u, k) in it.images" :key="k" :src="u" loading="lazy"
                           @click.stop="previewUrl = u" />
                    </span>
                    <span v-else class="tc-pc-noimg">—</span>
                    <span class="tc-pc-ops">
                      <button v-if="it.kind === 'batch' && (it.state === 'running' || it.state === 'queued')"
                              class="qq-btn sm danger" @click.stop="doCancelItem(it.raw.job_id || it.raw.seq)">取消</button>
                      <button v-if="it.kind === 'batch' && it.state === 'failed'"
                              class="qq-btn sm primary" @click.stop="doRetryItem(it.raw.job_id || it.raw.seq)">重试</button>
                      <button v-if="it.kind === 'batch' && it.state === 'done'"
                              class="qq-btn sm" @click.stop="doRerunItem(it.raw)">↻ 重跑</button>
                      <button v-if="it.kind === 'batch'"
                              class="qq-btn sm" @click.stop="jumpToTxt2Img(it.raw)">✈ 文生图</button>
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </div>

        </div>
      </section>

      <!-- 右：详情 + 结果预览 -->
      <section class="tc-col tc-detail">
        <header class="tc-col-head">
          <span class="tc-col-title">任务详情</span>
          <span v-if="selected" class="tc-detail-ops">
            <button class="qq-btn sm" @click="doPromote" :disabled="selected.state !== 'queued'">插队</button>
            <button class="qq-btn sm danger" @click="doCancel"
                    :disabled="['done','failed','canceled'].includes(selected.state)">取消</button>
          </span>
        </header>

        <div v-if="!selected" class="tc-empty">
          <div class="tc-empty-ico">🖱️</div>
          <div>点左边任意一条看详情</div>
        </div>

        <div v-else class="tc-detail-body">
          <div class="tc-detail-card">
            <div class="tc-kv">
              <span class="tc-k">任务号</span><span class="tc-v">#{{ selected.seq }}（{{ selected.job_id }}）</span>
            </div>
            <div class="tc-kv">
              <span class="tc-k">状态</span>
              <span class="tc-v"><span class="tc-state" :class="stateCls(selected.state)">{{ stateZh(selected.state) }}</span></span>
            </div>
            <div class="tc-kv">
              <span class="tc-k">平台号</span><span class="tc-v">{{ selected.task_id || '—' }}</span>
            </div>
            <div class="tc-kv" v-if="selectedTemplateName">
              <span class="tc-k">模板</span><span class="tc-v">{{ selectedTemplateName }}</span>
            </div>
            <div class="tc-kv"><span class="tc-k">来源</span>
              <span class="tc-v">{{ selected.scene === 'web' ? '管理面板' : (selected.group_id ? 'QQ 群 ' + selected.group_id : 'QQ 私聊') }}</span>
            </div>
            <div class="tc-kv" v-if="fmtParams(selected.params)">
              <span class="tc-k">参数</span><span class="tc-v">{{ fmtParams(selected.params) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.width && selected.height">
              <span class="tc-k">尺寸</span><span class="tc-v">{{ selected.width }} × {{ selected.height }}</span>
            </div>
            <div class="tc-kv" v-if="selected.ratio">
              <span class="tc-k">比例</span><span class="tc-v">{{ selected.ratio }}</span>
            </div>
            <div class="tc-kv" v-if="selected.size">
              <span class="tc-k">预设尺寸</span><span class="tc-v">{{ selected.size }}</span>
            </div>
            <div class="tc-kv" v-if="selected.name">
              <span class="tc-k">图片名称</span><span class="tc-v">{{ selected.name }}</span>
            </div>
            <div class="tc-kv" v-if="selected.busy_retries">
              <span class="tc-k">忙重试</span><span class="tc-v">{{ selected.busy_retries }} 次</span>
            </div>
            <div class="tc-kv" v-if="selected.error">
              <span class="tc-k">错误</span><span class="tc-v bad">{{ selected.error }}</span>
            </div>

            <div class="tc-kv" v-if="selected.enqueued_at">
              <span class="tc-k">入队时间</span><span class="tc-v">{{ fmtDT(selected.enqueued_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.started_at">
              <span class="tc-k">开始执行</span><span class="tc-v">{{ fmtDT(selected.started_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.finished_at">
              <span class="tc-k">完成时间</span><span class="tc-v">{{ fmtDT(selected.finished_at) }}</span>
            </div>
            <div class="tc-kv" v-if="selected.plan_index">
              <span class="tc-k">计划序号</span><span class="tc-v">{{ selected.plan_index }}</span>
            </div>
          </div>

          <!-- 正面提示词 -->
          <div class="tc-prompt-box" v-if="selected.prompt">
            <div class="tc-k">正面提示词</div>
            <div class="tc-prompt">{{ selected.prompt }}</div>
          </div>

          <!-- 负面提示词 -->
          <div class="tc-prompt-box" v-if="selected.negativePrompt || selected.negative_prompt">
            <div class="tc-k">负面提示词</div>
            <div class="tc-prompt">{{ selected.negativePrompt || selected.negative_prompt }}</div>
          </div>

          <!-- 结果预览：缩略图网格 -->
          <div v-if="selected.images && selected.images.length" class="tc-preview">
            <div class="tc-k">结果（{{ selected.images.length }} 张，点击看大图）</div>
            <div class="tc-grid">
              <img v-for="(u, i) in selected.images" :key="i" :src="absUrl(u)" :alt="'结果 ' + (i + 1)"
                   loading="lazy" @click="previewUrl = absUrl(u)" />
            </div>
          </div>
          <div v-else-if="selected.state === 'done'" class="tc-empty sm">
            <div class="tc-empty-ico">🖼️</div>
            <div>该任务没捞到图片地址</div>
          </div>
        </div>
      </section>
    </div>

    <!-- 下发任务区块已移除（2026-11-01）：现统一走「任务计划 → 导入计划」方式，不再需要独立下发表单 -->

    <!-- 大图预览（点击遮罩 / Esc 关闭） -->
    <Teleport to="body">
      <div v-if="previewUrl" class="tc-mask" @click="previewUrl = ''" @keydown.esc="previewUrl = ''" tabindex="0" ref="maskRef">
        <img :src="previewUrl" alt="预览" @click.stop />
        <button class="qq-btn tc-mask-close" @click="previewUrl = ''">✕</button>
      </div>
    </Teleport>

    <!-- 计划导入（2026-09-22 简化：模板 / 导入 / 生成 三块自由可用，不强制步骤。
         关联由后台承载：下载拿到的就是已保存的模板，编辑保存后下次下载即生效；前台不强限制顺序。 -->
    <Teleport to="body">
      <div v-if="planImportOpen" class="tc-mask" @click="onMaskClick" tabindex="0">
        <div class="tc-modal-wrap">
        <div class="tc-import-box tc-wiz-box" @click.stop>
          <div class="tc-import-head">
            <span>📂 计划导入 · 模板与计划</span>
            <button class="qq-btn sm" @click="planImportOpen = false">✕</button>
          </div>

          <!-- 区块 ①：参数模板（默认已保存好，要调整时编辑保存即可） -->
          <div class="tc-import-sec">
            <div class="tc-import-title">① 参数模板（已保存，按需调整）</div>
            <div class="tc-import-row">
              <label class="tc-radio" :class="{ on: cfgDrawerKind === 'local' }">
                <input type="radio" value="local" v-model="cfgDrawerKind" /> 🔴 本地生图参数
              </label>
              <label class="tc-radio" :class="{ on: cfgDrawerKind === 'online' }">
                <input type="radio" value="online" v-model="cfgDrawerKind" /> 🟢 在线生图参数
              </label>
              <span style="flex:1"></span>
              <button class="qq-btn sm" title="打开完整参数模板抽屉（原功能保留）" @click="openCfgDrawer(cfgDrawerKind)">⛶ 完整配置抽屉</button>
            </div>
            <div v-if="cfgLoading" class="tc-import-hint">参数模板加载中…</div>
            <div v-else class="tc-cfg-grid">
              <div v-for="f in drawerFields" :key="f.key" class="tc-cfg-row" :class="{ full: f.type === 'textarea' }">
                <div class="tc-cfg-head">
                  <label class="tc-cfg-label" :title="f.desc">{{ f.label }}</label>
                  <label v-if="!isCoreKey(f.key)" class="tc-cfg-switch">
                    <input type="checkbox" v-model="cfgEnabled[f.key]" />
                    <span class="tc-cfg-switch-tag">{{ cfgEnabled[f.key] !== false ? '启用' : '关闭' }}</span>
                  </label>
                </div>
                <textarea v-if="f.type === 'textarea'" v-model="cfgForm[f.key]" class="qq-input tc-cfg-input" rows="2" @mouseenter="activeJsonKey = f.key" @mouseleave="activeJsonKey = ''"/>
                <div v-if="f.key.endsWith('NEGATIVE_PROMPT')" class="tc-cfg-row full">
                  <label class="tc-cfg-label">{{ cfgDrawerKind === 'local' ? '本地正面词模板（前缀）' : '在线正面词模板（前缀）' }}</label>
                  <textarea v-model="cfgForm[cfgDrawerKind === 'local' ? 'LOCAL_POSITIVE_PREFIX' : 'DEFAULT_POSITIVE_PREFIX']" class="qq-input tc-cfg-input" rows="2" placeholder="masterpiece, best quality, " @mouseenter="activeJsonKey = cfgDrawerKind === 'local' ? 'LOCAL_POSITIVE_PREFIX' : 'DEFAULT_POSITIVE_PREFIX'" @mouseleave="activeJsonKey = ''"/>
                </div>
                <input v-else v-model="cfgForm[f.key]" :type="f.type === 'bool' ? 'checkbox' : (f.type === 'int' ? 'number' : 'text')" class="qq-input tc-cfg-input" @mouseenter="activeJsonKey = f.key" @mouseleave="activeJsonKey = ''" />
              </div>
            </div>
            <div class="tc-import-row" style="margin-top:10px">
              <button class="qq-btn sm" @click="saveT2iConfig">💾 保存模板到 bridge</button>
              <button class="qq-btn primary" @click="downloadEmptyPlanTemplate">⬇ 下载计划模板</button>
              <span v-if="cfgMsg" :style="{color: cfgBad ? '#f55' : '#4a4', fontSize:'12px'}">{{ cfgMsg }}</span>
            </div>
          </div>

          <!-- ②③ 并排横排（弹窗整体不滚动：内容过长时横向铺开） -->
          <div class="tc-wiz-bottom">
          <!-- 区块 ②：导入计划（下载模板 → 填好提示词 → 导入；前台不强制顺序） -->
          <div class="tc-import-sec tc-sec-import">
            <div class="tc-import-title">② 导入计划</div>
            <!-- 解析结果置顶展示（紧跟标题、不沉底），并直接预览导入的计划条目 -->
            <div v-if="planParseError" class="tc-wiz-err">解析失败：{{ planParseError }}</div>
            <template v-else-if="planItems.length">
              <div class="tc-wiz-ok" :class="{ bad: parseInvalidCount > 0 }">
                已解析 {{ planItems.length }} 条<template v-if="parseInvalidCount">，其中 {{ parseInvalidCount }} 条缺「正面提示词」</template><template v-else>，全部有效 ✓</template>
                <span v-if="planFile"> · {{ planFile.name }}</span>
              </div>
              <div class="tc-import-items">
                <div v-for="(it, i) in planItems" :key="i" class="tc-import-item" :class="{ bad: !it.valid }">
                  <span class="tc-import-item-idx">{{ it.index }}</span>
                  <span class="tc-import-item-name" :title="it.name">{{ it.name || '—' }}</span>
                  <span class="tc-import-item-prompt" :title="it.prompt || it.error">{{ it.prompt || it.error }}</span>
                  <span class="tc-import-item-tag">{{ it.valid ? '✓' : '缺提示词' }}</span>
                </div>
              </div>
            </template>
            <div class="tc-drop-zone"
                 :class="{ dragover: planDragOver, mini: planItems.length > 0 }"
                 @dragover.prevent="planDragOver = true"
                 @dragleave.prevent="planDragOver = false"
                 @drop.prevent="onPlanDrop">
              <svg class="tc-drop-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M9 13h6m-3-3v6m-9 1V7a2 2 0 012-2h5l2 2h5a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>
              <div class="tc-drop-text">{{ planItems.length ? '重新导入：拖拽或' : '拖拽填好的 JSON 文件到此处' }}</div>
              <div class="tc-drop-sub">支持 .json；先下载模板填好提示词后导入</div>
              <label class="qq-btn primary">
                选择文件
                <input type="file" accept=".json,application/json" @change="onPlanFileFromModal" ref="planFileRef" style="display:none" />
              </label>
            </div>
          </div>

          <!-- 区块 ③：生成计划（缺有效条目时点生成会自然提示，不前置拦截）；导入就绪后高亮引导 -->
          <div class="tc-import-sec tc-sec-gen" :class="{ ready: planItems.length > 0 && !planParseError }">
            <div class="tc-import-title">③ 生成计划</div>
            <div class="tc-import-row">
              <span class="tc-wiz-chip">📋 {{ planItems.length }} 条计划</span>
              <span class="tc-wiz-chip">{{ planChannel === 'local' ? '🖥 执行通道：本地 ComfyUI' : '☁️ 执行通道：在线云端' }}</span>
              <span class="tc-wiz-chip">模板：{{ t2iTemplateName }}</span>
            </div>
            <div class="tc-import-row" style="margin-top:10px">
              <button class="qq-btn" :disabled="planSaving" @click="importSaveDraft">💾 存为草稿计划</button>
              <button class="qq-btn primary" :disabled="planRunning" @click="importGenerate">▶ 生成计划（立即下发）</button>
            </div>
            <div class="tc-import-hint" style="margin-top:8px">存为草稿后可在「我的计划」页签一键下发 / 定时执行；立即下发直接进入排队队列。</div>
            <div v-if="planMsg" class="tc-wiz-msg" :class="{ bad: planBad }">{{ planMsg }}</div>
          </div>
          </div><!-- /tc-wiz-bottom -->
        </div>
        </div>
      </div>
    </Teleport>

    <!-- 参数模板抽屉 -->
    <Teleport to="body">
      <div v-if="cfgDrawerOpen" class="tc-mask" @click="closeCfgDrawer" tabindex="0">
        <div class="tc-modal-wrap">
        <!-- open 类必须显式绑定：CSS 里 .tc-drawer{width:0;opacity:0} 仅 .open 展开为 680px。
             此前从未绑定 → 抽屉打开后永远 0 宽不可见（只剩全屏暗遮罩），2026-09-22 修复。 -->
        <div class="tc-drawer open" :class="cfgDrawerDir">
          <div class="tc-drawer-head">
            <span>{{ cfgDrawerDir === 'left' ? '🔴 本地生图参数模板' : '🟢 在线生图参数模板' }}</span>
            <button class="qq-btn sm" @click="cfgDrawerOpen = false">✕</button>
          </div>
          <div class="tc-drawer-body">
              <div v-if="cfgLoading" class="tc-import-hint">加载中…</div>
              <div v-else class="tc-cfg-grid">
                <div v-for="f in drawerFields" :key="f.key" class="tc-cfg-row" :class="{ full: f.type === 'textarea' }">
                  <div class="tc-cfg-head">
                    <label class="tc-cfg-label" :title="f.desc">{{ f.label }}</label>
                    <label v-if="!isCoreKey(f.key)" class="tc-cfg-switch">
                      <input type="checkbox" v-model="cfgEnabled[f.key]" />
                      <span class="tc-cfg-switch-tag">{{ cfgEnabled[f.key] !== false ? '启用' : '关闭' }}</span>
                    </label>
                  </div>
                  <textarea v-if="f.type === 'textarea'" v-model="cfgForm[f.key]" class="qq-input tc-cfg-input" rows="2" @mouseenter="activeJsonKey = f.key" @mouseleave="activeJsonKey = ''"/>
                <!-- 正面词模板（bridge无此配置，前端硬编码） -->
                <div v-if="f.key.endsWith('NEGATIVE_PROMPT')" class="tc-cfg-row full">
                  <label class="tc-cfg-label">{{ cfgDrawerKind === 'local' ? '本地正面词模板（前缀）' : '在线正面词模板（前缀）' }}</label>
                  <textarea v-model="cfgForm[cfgDrawerKind === 'local' ? 'LOCAL_POSITIVE_PREFIX' : 'DEFAULT_POSITIVE_PREFIX']" class="qq-input tc-cfg-input" rows="2" placeholder="masterpiece, best quality, " @mouseenter="activeJsonKey = cfgDrawerKind === 'local' ? 'LOCAL_POSITIVE_PREFIX' : 'DEFAULT_POSITIVE_PREFIX'" @mouseleave="activeJsonKey = ''"/>
                </div>
                  <input v-else v-model="cfgForm[f.key]" :type="f.type === 'bool' ? 'checkbox' : (f.type === 'int' ? 'number' : 'text')" class="qq-input tc-cfg-input" @mouseenter="activeJsonKey = f.key" @mouseleave="activeJsonKey = ''" />

                </div>
              </div>
            <div class="tc-drawer-right">
              <div class="tc-drawer-right-head">配置 JSON（实时）</div>
              <div class="tc-json-preview" v-html="drawerJsonHighlighted"></div>
            </div>
          </div>
          <div class="tc-drawer-foot">
            <button class="qq-btn primary" @click="saveBridgeConfig">💾 保存到 bridge</button>
            <button class="qq-btn" @click="downloadEmptyPlanTemplate">⬇ 文生图本地空模板下载</button>
            <button class="qq-btn" @click="downloadDrawerTemplate">⬇ 本地在线生图模板下载</button>
            <span v-if="cfgMsg" :style="{color: cfgBad ? '#f55' : '#4a4', fontSize:'12px'}">{{ cfgMsg }}</span>
          </div>
        </div>
        </div>
      </div>
    </Teleport>

    <!-- ===== 图片选择器（批量放大 · 2026-09-12）===== -->
    <Teleport to="body">
      <div v-if="pickerOpen" class="pk-mask" tabindex="0" ref="pkMaskRef"
           @click.self="closePicker">
        <div class="pk-dialog" role="dialog" aria-label="选择要放大的图片">
          <header class="pk-head">
            <div>
              <div class="pk-title">🖼️ 选择要放大的图片</div>
              <div class="pk-sub">单击勾选 · Shift+单击连选 · Ctrl+A 全选筛选结果 · 再次点击取消</div>
            </div>
            <button class="qq-btn pk-close" @click="closePicker">✕</button>
          </header>

          <div class="pk-filters">
            <el-select v-model="filters.kind" class="qq-select tc-el-sel pk-sel" popper-class="qq-select-dropdown" title="任务类型">
              <el-option label="全部类型" value="" />
              <el-option label="文生图" value="t2i" />
              <el-option label="图生图" value="i2i" />
            </el-select>
            <el-select v-model="filters.date" class="qq-select tc-el-sel pk-sel" popper-class="qq-select-dropdown" title="日期">
              <el-option label="全部日期" value="" />
              <el-option label="今天" value="today" />
              <el-option label="近 3 天" value="3d" />
              <el-option label="近 7 天" value="7d" />
              <el-option label="自定义…" value="custom" />
            </el-select>
            <template v-if="filters.date === 'custom'">
              <el-date-picker v-model="filters.dateFrom" type="date" class="tc-el-pick pk-date"
                              format="YYYY-MM-DD" value-format="YYYY-MM-DD" title="开始日期"
                              placeholder="开始日期" :clearable="false" popper-class="tc-el-picker-popper" />
              <el-date-picker v-model="filters.dateTo" type="date" class="tc-el-pick pk-date"
                              format="YYYY-MM-DD" value-format="YYYY-MM-DD" title="结束日期"
                              placeholder="结束日期" :clearable="false" popper-class="tc-el-picker-popper" />
            </template>
            <input v-model.number="filters.sizeMin" type="number" min="0" step="0.1" placeholder="大小≥MB" class="qq-input pk-fi pk-num" />
            <input v-model.number="filters.sizeMax" type="number" min="0" step="0.1" placeholder="大小≤MB" class="qq-input pk-fi pk-num" />
            <input v-model.number="filters.wMin" type="number" min="0" step="64" placeholder="宽≥" class="qq-input pk-fi pk-num" />
            <input v-model.number="filters.hMin" type="number" min="0" step="64" placeholder="高≥" class="qq-input pk-fi pk-num" />
            <input v-model="filters.kw" placeholder="提示词关键词" class="qq-input pk-fi pk-kw" />
            <button class="qq-btn sm" @click="selectFiltered">全选筛选结果</button>
            <button class="qq-btn sm" @click="clearPicked">清空选择</button>
          </div>

          <div class="pk-grid">
            <div v-for="it in filteredPicker" :key="it.key" class="pk-cell"
                 :class="{ on: picked.has(it.key) }" :data-key="it.key"
                 @click="onCellClick(it, $event)">
              <img :src="it.url" loading="lazy" draggable="false" alt="" />
              <span class="pk-check">{{ picked.has(it.key) ? '✓' : '' }}</span>
              <span class="pk-cell-kind">{{ it.kindLabel }}</span>
              <span class="pk-cell-meta">{{ it.w ? it.w + '×' + it.h : '' }}{{ it.size ? ' · ' + fmtSize(it.size) : '' }}</span>
            </div>
            <div v-if="!pickerLoading && !filteredPicker.length" class="tc-empty pk-empty">
              <div class="tc-empty-ico">📭</div>
              <div>{{ pickerItems.length ? '没有符合条件的图片，放宽筛选试试' : '还没有出过图，先去生成几张' }}</div>
            </div>
          </div>

          <footer class="pk-foot">
            <span class="pk-count">{{ pickerLoading ? '加载中…'
              : ('已加载 ' + pickerItems.length + ' 张 · 筛选后 ' + filteredPicker.length + ' 张') }}</span>
            <button v-if="pickerHasMore && !pickerLoading" class="qq-btn tc-more pk-more ghost" @click="loadPicker(false)">加载更多</button>
            <span v-if="pickerError" class="pk-err">{{ pickerError }}</span>
            <div class="pk-bar" :class="{ show: picked.size }">
              <template v-if="picked.size">
                已选 <b>{{ picked.size }}</b> 张
                <button class="qq-btn primary sm" @click="confirmPicker">加入计划</button>
              </template>
            </div>
          </footer>
        </div>
      </div>
    </Teleport>

    <!-- ===== 计划定时执行设置（2026-09-13）===== -->
    <Teleport to="body">
      <div v-if="schedOpen" class="tc-sched-mask" tabindex="0" ref="schedMaskRef"
           @click.self="closeSched">
        <div class="tc-sched-dialog" role="dialog" aria-label="计划定时执行">
          <header class="tc-sched-head">
            <div>
              <div class="tc-sched-title">⏰ 定时执行计划</div>
              <div class="tc-sched-sub">{{ schedPlan ? schedPlan.name : '' }} · 到点自动下发到队列（等同点「下发」）</div>
            </div>
            <button class="qq-btn sm ghost tc-sched-close" @click="closeSched">✕</button>
          </header>
          <div class="tc-sched-body">
            <div class="tc-sched-info" v-if="schedPlan">
              <span class="tc-si-chip">📦 {{ planCountOf(schedPlan) }} 条</span>
              <span class="tc-si-chip">⏱ {{ planEta(schedPlan) }}</span>
              <span class="tc-si-chip">🧩 {{ schedTemplateName }}</span>
            </div>
            <div class="tc-sched-row">
              <span class="tc-sched-lab">执行模板</span>
              <el-select v-model="schedTemplateId" class="qq-select tc-el-sel" popper-class="qq-select-dropdown"
                         :disabled="schedBusy" :title="schedTplDefaultLabel"
                         placeholder="选择执行使用的模板">
                <el-option :label="schedTplDefaultLabel" value="" />
                <el-option v-for="t in schedTplOptions" :key="t.id" :label="t.name" :value="t.id" />
              </el-select>
            </div>
            <div v-if="!schedTplOptions.length" class="tc-sched-err">
              未取到可用模板列表（检查主项目 7788 模板库），将按默认模板执行。
            </div>
            <div class="tc-sched-row">
              <span class="tc-sched-lab">执行时间</span>
              <el-date-picker v-model="schedAt" type="datetime" class="tc-el-pick"
                              format="YYYY-MM-DD ddd HH:mm" value-format="YYYY-MM-DDTHH:mm"
                              :clearable="false" :disabled="schedBusy"
                              placeholder="选择执行时间" popper-class="tc-el-picker-popper" />
            </div>
            <div class="tc-sched-row">
              <span class="tc-sched-lab">重复</span>
              <el-select v-model="schedRepeat" class="qq-select tc-el-sel" popper-class="qq-select-dropdown" :disabled="schedBusy">
                <el-option label="只执行一次" value="none" />
                <el-option label="每天同一时刻（到点自动下发）" value="daily" />
              </el-select>
            </div>
            <div class="tc-sched-quick">
              <button class="qq-btn sm" @click="quickSched(5)">+5 分钟</button>
              <button class="qq-btn sm" @click="quickSched(30)">+30 分钟</button>
              <button class="qq-btn sm" @click="quickSched(60)">+1 小时</button>
              <button class="qq-btn sm" @click="quickSched(0, 'tomorrow')">明早 9:00</button>
            </div>
            <div v-if="schedErr" class="tc-sched-err">{{ schedErr }}</div>
            <div class="tc-sched-hint">时间按本机时区。到点由 bridge 后台调度器自动下发（每 15 秒扫描一次）；「每天」会在同一时刻循环执行。</div>
          </div>
          <footer class="tc-sched-foot">
            <button v-if="schedPlan && schedPlan.schedule_enabled" class="qq-btn sm danger"
                    :disabled="schedBusy" @click="clearSched">取消定时</button>
            <span class="tc-sched-sp"></span>
            <button class="qq-btn sm" @click="closeSched">关闭</button>
            <button class="qq-btn primary sm" :disabled="schedBusy || !schedAt" @click="saveSched">
              {{ schedBusy ? '保存中…' : '保存定时' }}
            </button>
          </footer>
        </div>
      </div>
    </Teleport>
  </div>
  </el-config-provider>
</template>

<script setup>
// ============================================================================
// QQ 任务中心 —— 监控 / 下发 / 查看 / 排队 / 预览
// 铁律：
//   · 队列数据来自手机上的官方机器人 8081（与主项目 7788 无关），前端合并两侧渲染；
//   · 轮询刷新，onUnmounted 必须清 timer（OPS-01 临时资源请求内释放）；
//   · 历史列表用「加载更多 + 进度指示」（本项目既定分页范式，非数字分页）；
//   · 不用 window.confirm/alert（项目铁律），失败一律 inline 提示。
// ============================================================================
import { ref, reactive, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { qqQueueGet, qqQueueRecent, qqQueueSubmit, qqQueueCancel, qqQueuePromote, qqQueueRetry, qqQueueBatch, t2iHistory, t2iTemplatesList,
  qqBatchList, qqBatchDetail, qqBatchCancel, qqBatchResume, qqBatchRetryFailed, qqPlanList, qqPlanGet, qqPlanSave, qqPlanDelete, qqPlanRun,
  qqPlanSchedule } from '../api.js'
import { toast } from '../store.js'
import { useRouter } from 'vue-router'
import { BRIDGE_BASE } from '../qqEndpoint.js'
const router = useRouter()
// 下拉框记忆：刷新不丢（与主项目 usePersistedState 同机制，落 localStorage）
import { usePersistedState } from '../composables/usePersist'

// SIZES / RATIOS 随「下发任务」表单移除（2026-11-01），现统一走「导入计划」方式

const snap = ref({ ok: true, max: 20, queued: [], running: null, history: [], queued_count: 0, running_count: 0 })
const recent = ref([])
const loading = ref(false)
const error = ref('')
const view = ref('queued')
const selected = ref(null)
// 下发任务区块已移除（2026-11-01）：相关状态变量随之删除，现统一走「导入计划」方式
const previewUrl = ref('')
const maskRef = ref(null)

// ---- 计划管理（2026-09-12 新增）----
const batches = ref([])          // 运行中的批次聚合（来自 /api/qq/queue/batches）
const plans = ref([])            // 我的计划草稿（来自 /api/qq/plans）
const batchDetail = ref(null)    // 当前展开批次的明细
const detailError = ref('')      // 明细加载失败提示（非空时明细区显示错误 + 重试，替代永久「加载中…」）
const draftsOpen = ref(false)    // 草稿计划区是否展开（不占页签，默认收起）
const planImportOpen = ref(false)   // 导入/导出弹窗
const planDragOver = ref(false)   // 拖拽上传状态
const expandedPlans = ref({})  // 展开的计划 {planId: 详情数组}
const selectedPlan = ref(null)  // 当前选中的计划（右侧详情显示）
const planDetails = ref({})  // 计划详情缓存
const t2iConfigFields = ref([])
const cfgForm = ref({})
const cfgEnabled = ref({})
const activeJsonKey = ref('')
const cfgDrawerOpen = ref(false)
const cfgDrawerDir = ref('right')   // 'right'=在线从右滑 / 'left'=本地从左滑
const cfgDrawerKind = ref('online') // 'online' / 'local'
const cfgLoading = ref(false)
const cfgMsg = ref('')
const cfgBad = ref(false)
const planSaving = ref(false)    // 存为计划提交中

// ---- 计划定时执行（2026-09-13）----
const schedOpen = ref(false)          // 定时设置弹窗
const schedPlan = ref(null)           // 正在设置定时的计划
const schedAt = ref('')               // datetime-local 值 'YYYY-MM-DDTHH:mm'（本机时区）
// schedRepeat / schedTemplateId 见下方「下拉框记忆」computed 桥接（持久化）
const schedBusy = ref(false)
const schedErr = ref('')
const schedMaskRef = ref(null)
// 计划类型：第一个条目「类型:'放大'」即为放大计划，决定用哪套模板下拉
const schedIsUpscale = computed(() => {
  const p = schedPlan.value
  if (!p) return false
  try {
    const arr = JSON.parse(p.json_text || '[]')
    if (Array.isArray(arr) && arr[0] && typeof arr[0] === 'object') {
      return arr[0]['类型'] === '放大'
    }
  } catch (_) { /* 忽略 */ }
  return false
})
const schedTplOptions = computed(() => schedIsUpscale.value ? upTemplates.value : t2iTplOptions.value)
const schedTplDefaultLabel = computed(() =>
  schedIsUpscale.value ? '默认（内置放大模型）' : '默认（后端 QQ 默认模板）')
// 实时反映当前下拉选择的模板名（与可编辑下拉保持一致，改动即更新 info chip）
const schedTemplateName = computed(() => {
  const id = schedTemplateId.value
  if (!id) return schedTplDefaultLabel.value
  const hit = schedTplOptions.value.find((t) => t.id === id)
  return hit ? hit.name : ('模板 ' + id)
})

// ---- 生图计划（JSON 批量下发）----
const planFile = ref(null)
const planFileRef = ref(null)
const planText = ref('')
const planItems = ref([])
const planParseError = ref('')
const planChannel = ref('local')
const planRunning = ref(false)
const planMsg = ref('')
const planBad = ref(false)

// ---- 图片批量放大（2026-09-12 新增）----
const planKind = ref('t2i')          // 't2i' 生图计划 | 'upscale' 图片批量放大
// upScale / upTemplateId / t2iTemplateId 见下方「下拉框记忆」computed 桥接（持久化）
const upPlanItems = ref([])          // 已加入计划的图片 [{key,rel,url,name,prompt,w,h,size,created,kindLabel}]
const upTemplates = ref([])          // 可选放大模板（导入的 ComfyUI 工作流，mode=custom）
// 生图计划模板（2026-09-13）：本地通道专用，选中后写进计划每一项的「模板」字段，
// 覆盖后端 settings 里的 QQ 默认模板；在线云端无模板概念，故不显示该下拉。
const t2iTplOptions = ref([])        // 可选生图模板（排除有图入的 LoadImage 工作流）
const PICKER_PAGE_SIZE = 100
const pickerOpen = ref(false)
const pickerLoading = ref(false)
const pickerError = ref('')
const pickerItems = ref([])          // 选择器已加载的图片（平铺所有任务）
const pickerPage = ref(0)
const pickerHasMore = ref(false)
const picked = ref(new Set())        // 选中 key 集合（整体替换触发响应式）
const anchorKey = ref(null)          // Shift 连选锚点
const pkMaskRef = ref(null)
const filters = reactive({
  kind: '', date: '', dateFrom: '', dateTo: '',
  sizeMin: '', sizeMax: '', wMin: '', hMin: '', kw: '',
})

// 下发任务表单已移除（2026-11-01），相关 reactive 一并删除

// ============ 下拉框记忆（刷新不丢）============
// 集中持久化本组件所有 el-select 的选择；用 computed get/set 桥接原变量名，
// 保持既有 script / template 引用不变。form / filters 是含非下拉字段的 reactive 对象，
// 仅桥接下拉相关成员（resolution/ratio/kind/date），其余成员不持久化。
const tcSel = usePersistedState('wn_qq_taskcenter_sel', {
  t2iTemplateId: '', upScale: 2, upTemplateId: '',
  resolution: '', ratio: '', kind: '', date: '',
  schedTemplateId: '', schedRepeat: 'none',
})
const t2iTemplateId = computed({ get: () => tcSel.t2iTemplateId, set: (v) => { tcSel.t2iTemplateId = v } })
const upScale = computed({ get: () => tcSel.upScale, set: (v) => { tcSel.upScale = v } })
const upTemplateId = computed({ get: () => tcSel.upTemplateId, set: (v) => { tcSel.upTemplateId = v } })
const schedTemplateId = computed({ get: () => tcSel.schedTemplateId, set: (v) => { tcSel.schedTemplateId = v } })
const schedRepeat = computed({ get: () => tcSel.schedRepeat, set: (v) => { tcSel.schedRepeat = v } })
// filters 的下拉成员：初始化读回记忆，变更实时同步
filters.kind = tcSel.kind
filters.date = tcSel.date
watch(() => filters.kind, (v) => { tcSel.kind = v })
watch(() => filters.date, (v) => { tcSel.date = v })

let timer = null

// ---- 计算 ----
const queueAlive = computed(() => !!snap.value.consumer_alive)

// ============ 5 状态页签（2026-09-15）============
// 一行 = 一个「计划 / 任务组」：批次按 batch_id 成组；非批次的单条 QQ 任务各自成组，
// 保证「无论什么任务，只要执行了（成功或失败），都能在对应页签里查到」。
// 归类 bucket 由后端 batches_summary() 给出单一真源，前端只做筛选与展示。
const TABS = [
  { key: 'plans', label: '我的计划', title: '📁 我的计划（草稿）', sub: '保存的计划模板，可一键下发 / 定时执行 / 复用',
    ico: '📁', empty: '还没有保存的计划 — 在上方选好 JSON 后点「💾 存为计划」' },
  { key: 'queued', label: '排队中', title: '⏳ 排队中', sub: '计划内全部条目仍在排队，尚未开始执行',
    ico: '⏳', empty: '没有排队中的计划 — 现在下发立刻就能跑' },
  { key: 'running', label: '运行中', title: '⚡ 运行中', sub: '计划正在执行（有明细在跑，其余排队等待）',
    ico: '⚡', empty: '没有正在执行的计划' },
  { key: 'done', label: '已完成', title: '✅ 已完成', sub: '计划内全部条目执行成功',
    ico: '✅', empty: '还没有全部成功的计划' },
  { key: 'failed', label: '失败', title: '❌ 失败', sub: '计划已执行完毕且存在失败条目（可点开看原因 / 重试）',
    ico: '❌', empty: '没有失败的计划' },
  { key: 'partial', label: '已执行未完成', title: '🕒 已执行未完成',
    sub: '计划有部分条目执行过（成功或失败）但整体没跑完 —— 例：30 条只跑了 4 条',
    ico: '🕒', empty: '没有执行未完成的计划' },
]
const TAB_META = Object.fromEntries(TABS.map((t) => [t.key, t]))
const BUCKET_ZH = { queued: '排队中', running: '运行中', done: '已完成', failed: '失败', partial: '已执行未完成' }
const bucketZh = (b) => BUCKET_ZH[b] || b
const bucketCls = (b) => ({ paused: b === 'partial', bad: b === 'failed', run: b === 'running' })
// 计划名称：批次用落库的 batch_name；单条 QQ 任务直接用提示词当标题（否则整列都是「未命名计划」没法认）
const groupTitle = (g) => (g && (g.name || (g.kind === 'single' && g.job ? g.job.prompt : ''))) || '(未命名计划)'

// 所有计划/任务组（来自 /api/qq/queue/batches，含活跃队列 + 历史）
const groups = computed(() => batches.value || [])
// 统一展开钥匙：'p:<plan_id>' = 草稿计划 / '<group.key>' = 状态页签批次（单一真源，替代 selectedBatchId + expandedPlans 双套）
const openKey = ref('')
// 当前页签要渲染的统一卡片列表（草稿 + 5 状态页签共用同一套模板）
const cards = computed(() => {
  if (view.value === 'plans') return plans.value.map(draftCard)
  return groups.value.filter((g) => g.bucket === view.value).map(groupCard)
})
// 当前展开的明细条目（统一列表：草稿子计划 / 批次明细共用）
const detailList = computed(() => {
  const key = openKey.value
  if (!key) return []
  if (key.startsWith('p:')) {
    const pid = key.slice(2)
    const arr = (expandedPlans.value && expandedPlans.value[pid]) || []
    return arr.map((item, i) => ({
      key: 'sp' + i, index: item.index || (i + 1), prompt: item.prompt || '（无提示词）',
      size: sizeLabel(item), state: 'pending', stateLabel: '待下发', stateCls: '',
      time: '—', images: [], raw: item, kind: 'draft',
    }))
  }
  const items = (batchDetail.value && batchDetail.value.items) || []
  return items.map((it, i) => ({
    key: it.job_id || it.seq, index: it.plan_index || (i + 1), prompt: it.prompt || '（无提示词）',
    size: sizeLabel(it), state: it.state, stateLabel: stateZh(it.state), stateCls: stateCls(it.state),
    time: it.state === 'done' ? fmtDT(it.finished_at)
      : (it.finished_at ? fmtDT(it.finished_at) : fmtDT(it.started_at)),
    images: (it.images || []).map((u) => absUrl(u)), raw: it, kind: 'batch',
  }))
})
const detailKind = computed(() => (openKey.value.startsWith('p:') ? 'draft' : 'batch'))
// 明细是否仍在加载：草稿看 expandedPlans[pid] 是否已回填（null=加载中）；批次看 batchDetail 是否就绪。
// 没有这个判定，「加载失败/空明细」都会永远停在「加载中…」（2026-09-21 用户反馈卡住根因之一）。
const detailLoading = computed(() => {
  const key = openKey.value
  if (!key || detailError.value) return false
  if (key.startsWith('p:')) {
    const v = expandedPlans.value[key.slice(2)]
    return v === null || v === undefined
  }
  return !batchDetail.value
})
// 明细加载失败后的重试入口（草稿 / 批次 / 老式 b:id 三路分发）
async function retryOpenDetail() {
  const key = openKey.value
  if (!key) return
  detailError.value = ''
  if (key.startsWith('p:')) { await loadPlanDetail(key.slice(2)); return }
  const g = groups.value.find((x) => x.key === key)
  if (g) { await loadGroupDetail(g); return }
  try {
    const d = await qqBatchDetail(key.slice(2))
    if (d && d.ok) batchDetail.value = d
  } catch (e) { detailError.value = '明细加载失败：' + (e && e.message ? e.message : e) }
}
const currentDraftId = computed(() => (openKey.value.startsWith('p:') ? openKey.value.slice(2) : ''))
// 卡片模型：草稿
function draftCard(p) {
  const stateLabel = p.schedule_enabled ? '⏰ 定时' : (p.last_run_batch ? '已执行' : '草稿')
  const stateCls = p.schedule_enabled ? 'warn' : (p.last_run_batch ? 'ok' : '')
  const actions = [
    { label: p.schedule_enabled ? '⏰ 定时中' : '⏰ 定时', cls: p.schedule_enabled ? 'warn' : '', fn: () => openSched(p) },
    { label: '删除', cls: 'danger', fn: () => doPlanDelete(p.plan_id) },
  ]
  // 已执行过的计划：保留「查看上次批次」跳转（统一为普通操作按钮，不破坏 UI 一致性）
  if (p.last_run_batch) actions.push({ label: '查看上次批次', cls: '', fn: () => gotoRun(p.last_run_batch) })
  const dates = [
    { k: '导入', v: fmtTs(p.created_at) },
    { k: '执行', v: p.last_run_at ? fmtTs(p.last_run_at) : '—' },
  ]
  if (p.schedule_enabled) dates.push({ k: '定时', v: fmtTs(p.schedule_at) })
  return {
    key: 'p:' + p.plan_id, kind: 'draft', title: p.name || '（未命名计划）', channel: p.channel || 'local',
    stateLabel, stateCls, showProgress: false, count: planCountOf(p),
    meta: '🧩 ' + planTemplateName(p) + (planEta(p) ? ' · ' + planEta(p) : ''),
    dates, actions, raw: p,
  }
}
// 卡片模型：批次 / 单条任务组
function groupCard(g) {
  const actions = []
  if (g.kind === 'batch') {
    actions.push(g.paused
      ? { label: '恢复', cls: '', fn: () => doBatchResume(g.batch_id) }
      : { label: '暂停', cls: '', fn: () => doBatchCancel(g.batch_id) })
  }
  if (g.failed) actions.push({ label: '重试失败 ' + g.failed, cls: 'warn', fn: () => doBatchRetryFailed(g) })
  const dates = [
    { k: '计划', v: fmtDT(g.created_at) },
    { k: '开始', v: fmtDT(g.started_at) },
    { k: '完成', v: fmtDT(g.finished_at) },
  ]
  return {
    key: g.key, kind: 'batch', title: groupTitle(g), channel: g.channel || 'local',
    stateLabel: bucketZh(g.bucket), stateCls: bucketCls(g.bucket), showProgress: true,
    done: g.done, total: g.total, progress: g.progress, failed: g.failed,
    dates, tail: g.done + ' 成功 · ' + g.failed + ' 失败 · ' + g.unfinished + ' 未完成（共 ' + g.total + '）', actions, raw: g,
  }
}
// 尺寸展示：宽×高 优先，其次预设尺寸，否则 —
function sizeLabel(o) {
  const w = o.width || o.w, h = o.height || o.h
  if (w && h) return w + '×' + h
  if (o.size) return o.size
  return '—'
}
// 点卡片：展开 / 收起；草稿走 expandedPlans，批次走 batchDetail（单一 openKey 驱动）
async function toggleCard(c) {
  if (openKey.value === c.key) { openKey.value = ''; batchDetail.value = null; detailError.value = ''; return }
  openKey.value = c.key
  batchDetail.value = null
  detailError.value = ''
  if (c.kind === 'batch') {
    const g = groups.value.find((x) => x.key === c.key)
    if (g) await loadGroupDetail(g)
  } else {
    if (c.raw) selectPlan(c.raw)
    openPlanDetail(c.key.slice(2))
  }
}
const tabCounts = computed(() => {
  const c = { plans: plans.value.length, queued: 0, running: 0, done: 0, failed: 0, partial: 0 }
  for (const g of groups.value) if (c[g.bucket] !== undefined) c[g.bucket] += 1
  return c
})
// 顶部监控卡「已完成 / 失败」= 真实任务条数（页签数字是计划个数，口径不同故分开算）
const doneCount = computed(() => groups.value.reduce((s, g) => s + (g.done || 0), 0))
const failedCount = computed(() => groups.value.reduce((s, g) => s + (g.failed || 0), 0))
const planCount = computed(() =>
  planKind.value === 't2i' ? planItems.value.length : upPlanItems.value.length)

// ---- 数据 ----
async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const [q, r] = await Promise.all([
      qqQueueGet().catch(() => null),
      qqQueueRecent(50).catch(() => null),
    ])
    if (q && q.ok) snap.value = q
    if (r && Array.isArray(r.items)) recent.value = r.items
    if (!q && !r) error.value = '连不上 QQ 机器人服务（8080），确认 bridge 在跑'
    // 计划/任务组聚合：5 个状态页签 + 顶部计数都依赖它，故每轮都拉（失败不阻断主刷新）
    try { await loadPlans() } catch (_) { /* 忽略，不阻断主刷新 */ }
    // 展开中的计划跟着刷新（明细进度 / 日期会实时变）
    await reloadOpenGroup()
    // 选中项跟着刷新（看进度会实时变）
    if (selected.value) {
      const cur = [...(snap.value.queued || []), ...(recent.value || []), snap.value.running]
        .find((j) => j && j.job_id === selected.value.job_id)
      if (cur) selected.value = cur
    }
  } catch (e) {
    error.value = '刷新失败：' + (e.message || e)
  } finally {
    loading.value = false
  }
}

// 从 params（字符串或对象两种形态）统一提取生图参数 —— 6 页签右栏字段集一致的单一真源。
// 此前只处理字符串形态：后端把 params 作为对象返回时整个提取被跳过，
// 批次任务的 负面词/模板/宽高/比例/尺寸/图片名称 全部丢失，右栏字段集与草稿不一致（2026-09-21 实测）。
function extractParams(unified, params) {
  if (!params || typeof params !== 'object') return
  unified.prompt = unified.prompt || params.prompt || params['正面提示词']
  unified.negativePrompt = unified.negativePrompt || params.negative_prompt || params.negative || params['负面提示词']
  unified.width = unified.width || params.width || params['宽']
  unified.height = unified.height || params.height || params['高']
  unified.ratio = unified.ratio || params.ratio || params['比例']
  unified.size = unified.size || params.size || params['尺寸']
  unified.name = unified.name || params.name || params['图片名称']
  unified.template_id = unified.template_id || params.template_id || params['模板']
}

function select(j) {
  if (!j) {
    selected.value = null
    return
  }
  // 统一处理不同来源的数据，提取统一字段
  const unified = { ...j }

  // params 兼容字符串 / 对象两种形态：字符串先解析，再走同一套提取
  if (unified.params && typeof unified.params === 'string') {
    try {
      unified.params = JSON.parse(unified.params)
    } catch (e) {
      // params 不是 JSON，忽略（fmtParams 对非对象返回空，避免 Object.entries 逐字符乱码）
      unified.params = null
    }
  }
  extractParams(unified, unified.params)

  // 兼容不同字段名
  unified.negativePrompt = unified.negativePrompt || unified.negative_prompt
  unified.ratio = unified.ratio || unified.aspect_ratio
  unified.size = unified.size || unified.resolution

  selected.value = unified
}

// ---- 操作 ----
async function doCancel() {
  if (!selected.value) return
  const t = String(selected.value.seq)
  try {
    const res = await qqQueueCancel(t)
    if (res.ok) toast.success(`已取消 #${t}`)
    else toast.error(res.error || '取消失败')
  } catch (e) {
    toast.error('取消失败：' + (e.message || e))
  }
  await refresh()
}

async function doPromote() {
  if (!selected.value) return
  const t = String(selected.value.seq)
  try {
    const res = await qqQueuePromote(t)
    if (res.ok) toast.success(`已把 #${t} 提到队首`)
    else toast.error(res.error || '插队失败')
  } catch (e) {
    toast.error('插队失败：' + (e.message || e))
  }
  await refresh()
}

// ---- 生图计划 ----
// 共用：把选中的 JSON 文件载入并解析（文件选择与拖拽导入两条入口共用，2026-09-22 收敛）
async function loadPlanFileObj(f) {
  planFile.value = f
  planText.value = ''
  planItems.value = []
  planParseError.value = ''
  planMsg.value = ''
  planBad.value = false
  try {
    const text = await f.text()
    planText.value = text
    const data = JSON.parse(text)
    const items = parsePlanData(data)
    planItems.value = items
    if (!items.length) planParseError.value = '文件里没有任务项，请在「任务」数组里填正面提示词'
  } catch (err) {
    planParseError.value = '解析失败：' + (err.message || err)
  }
}

async function onPlanFile(e) {
  const f = e.target.files && e.target.files[0]
  if (!f) return
  await loadPlanFileObj(f)
}

// 拖拽导入（旧模板引用但从未定义——拖拽导入一直静默失效，2026-09-22 顺手补齐）
function onPlanDrop(e) {
  planDragOver.value = false
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]
  if (!f) return
  loadPlanFileObj(f)
}

// 弹窗内文件选择（包装 onPlanFile）
function onPlanFileFromModal(e) {
  onPlanFile(e)
  e.target.value = ''
}

// ---- 计划导入弹窗（2026-09-22 简化：不强制步骤，默认有已保存模板）----
// 模板编辑与导入后台强关联：下载的计划模板实时消费 cfgForm 的宽/高/负面词。
// 复用既有状态：cfgForm/cfgEnabled/t2iConfigFields（参数模板）、planFile/planText/planItems（导入解析）、
// runPlan/qqPlanSave（生成/存草稿）——不新增后端端点，不影响现有业务行为。
// 前台不限制操作顺序：模板按需编辑保存，计划随时导入、随时生成。

function openPlanImportWizard() {
  planImportOpen.value = true
  // 参数模板字段惰性加载（首次打开拉一次，之后复用缓存）
  if (!t2iConfigFields.value.length) loadBridgeConfig()
}

// 解析无效条目数（导入后展示用：有条目且有正面提示词才算有效）
const parseInvalidCount = computed(() => planItems.value.filter((x) => !x.valid).length)

// 生图模板中文名（汇总 chip 展示用；列表没加载/找不到映射时退回原始 id）
const t2iTemplateName = computed(() => {
  if (!t2iTemplateId.value) return '默认（后端 QQ 默认模板）'
  const t = t2iTplOptions.value.find((x) => x.id === t2iTemplateId.value)
  return (t && t.name) ? t.name : t2iTemplateId.value
})

// 存为草稿计划（复用 doPlanSave 的 t2i 分支逻辑，成功后刷新「我的计划」）
async function importSaveDraft() {
  if (!planText.value || !planItems.value.length) { toast.error('请先导入 JSON 计划'); return }
  const invalid = planItems.value.filter((x) => !x.valid)
  if (invalid.length) { toast.error(`有 ${invalid.length} 条缺少正面提示词，请补全后再导入`); return }
  planSaving.value = true
  try {
    const res = await qqPlanSave(
      (planFile.value && planFile.value.name) || defaultBatchName('t2i', planItems.value.length),
      planChannel.value,
      applyT2iTemplate(planText.value))
    if (res.ok) {
      toast.success('已存为草稿计划，可在「我的计划」页签一键下发 / 定时执行')
      planImportOpen.value = false   // 存草稿成功即收起弹窗，直接回页面见「我的计划」，无需手动关
      await loadPlans()
    } else toast.error(res.error || '保存失败')
  } catch (e) {
    toast.error('保存失败：' + (e.message || e))
  } finally {
    planSaving.value = false
  }
}

// 生成计划（立即下发 = 复用 runPlan 的 qqQueueBatch 链路；成功后关弹窗并跳「排队中」）
async function importGenerate() {
  await runPlan()
  if (!planBad.value && planMsg.value) {
    toast.success(planMsg.value)
    planImportOpen.value = false
  }
}

// 统一解析：支持纯数组 和 对象格式（对象里带「任务」数组）
function parsePlanData(data) {
  if (!Array.isArray(data)) {
    const taskArr = data['任务'] || data.tasks || data.plans || data.items || []
    if (!Array.isArray(taskArr)) return []
    data = taskArr
  }
  const items = []
  for (let i = 0; i < data.length; i++) {
    const it = data[i] || {}
    const prompt = String(it['正面提示词'] || it.prompt || '').trim()
    const negativePrompt = String(it['负面提示词'] || it.negative_prompt || '').trim()
    const name = String(it['图片名称'] || it.name || '').trim()
    const w = parseInt(it['宽'] || it.width) || null
    const h = parseInt(it['高'] || it.height) || null
    const ratio = String(it['比例'] || it.ratio || '').trim()
    const size = String(it['尺寸'] || it.size || '').trim()
    items.push({
      index: it['序号'] || it.index || (i + 1),
      name, 
      width: w, 
      height: h, 
      prompt,
      negativePrompt,
      ratio,
      size,
      raw: it,  // 保留原始数据
      valid: !!prompt,
      error: prompt ? '' : '缺 正面提示词',
    })
  }
  return items
}

// 粘贴 JSON 文本解析
function onPastePlan() {
  const text = planPasteText.value.trim()
  if (!text) return
  planFile.value = null
  planText.value = text
  planItems.value = []
  planParseError.value = ''
  planMsg.value = ''
  planBad.value = false
  try {
    const data = JSON.parse(text)
    const items = parsePlanData(data)
    planItems.value = items
    if (!items.length) {
      planParseError.value = '没有任务项，请在「任务」数组里填正面提示词'
      return
    }
    planImportOpen.value = false
    toast.success(`已解析 ${items.length} 条计划`)
  } catch (err) {
    planParseError.value = 'JSON 解析失败：' + (err.message || err)
  }
}

// 导出当前计划为 JSON 下载
function exportPlan() {
  if (!planItems.value.length) return
  const data = planItems.value.map((it, i) => ({
    '序号': it.index || (i + 1),
    '图片名称': it.name || '',
    '正面提示词': it.prompt || '',
    '宽': it.w || 1024,
    '高': it.h || 1440,
  }))
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `生图计划_${new Date().toISOString().slice(0,10)}_${data.length}条.json`
  a.click()
  URL.revokeObjectURL(url)
  toast.success('已导出 JSON 文件')
}

// 下载示例模板
function downloadTemplate(kind) {
  // 空批量计划模板（数组格式，导入后直接解析生成计划）
  const count = kind === 't2i' ? 1 : 5
  const data = []
  for (let i = 1; i <= count; i++) {
    data.push({
      '序号': i,
      '图片名称': '',
      '正面提示词': '',
      '宽': 1024,
      '高': 1440,
    })
  }
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = kind === 't2i' ? '生图空模板.json' : '批量空模板.json'
  a.click()
  URL.revokeObjectURL(url)
  toast.success('空模板已下载')
}

async function loadBridgeConfig() {
  cfgLoading.value = true
  cfgMsg.value = ''
  try {
    const r = await fetch(BRIDGE_BASE + '/api/qq/config')
    const d = await r.json()
    const items = []
    d.groups?.forEach(g => g.items?.forEach(it => items.push(it)))
    t2iConfigFields.value = items
    const form = {}
    const enabled = {}
    items.forEach(it => {
      form[it.key] = it.value
      enabled[it.key] = isCoreKey(it.key) ? true : !!it.value
    })
    // 正面词模板前缀：后端无此配置项，前端给默认值，让表单有初始内容、JSON 预览也能看到
    if (!form['LOCAL_POSITIVE_PREFIX']) form['LOCAL_POSITIVE_PREFIX'] = 'masterpiece, best quality, '
    if (!form['DEFAULT_POSITIVE_PREFIX']) form['DEFAULT_POSITIVE_PREFIX'] = 'masterpiece, best quality, '
    cfgForm.value = form
    cfgEnabled.value = enabled
    // 从 localStorage 恢复用户自定义的启用/关闭状态（覆盖默认推断）
    try {
      const saved = JSON.parse(localStorage.getItem('qq_cfg_enabled') || '{}')
      for (const k of Object.keys(saved)) {
        if (!isCoreKey(k)) cfgEnabled.value[k] = !!saved[k]
      }
    } catch (_) { /* 忽略损坏的 localStorage */ }
  } catch (e) {
    cfgMsg.value = '加载失败: ' + e.message
    cfgBad.value = true
  } finally {
    cfgLoading.value = false
  }
}

const drawerFields = computed(() => {
  const prefix = cfgDrawerKind.value === 'local' ? 'LOCAL_' : 'DEFAULT_'
  return t2iConfigFields.value.filter(f => {
    if (!f.key.startsWith(prefix)) return false
    if (f.key.endsWith('TEMPLATE_ID')) return false
    if (f.key === 'DEFAULT_VIDEO_MODEL' || f.key === 'LOCAL_STYLE' || f.key === 'LOCAL_ENHANCE' || f.key === 'LOCAL_ORCHESTRATOR') return false
    return true
  })
})

// 构建空模板（纯数组，和附件框架一致，右侧预览和下载共用）
function buildEmptyPlanTemplate() {
  const wKey = cfgDrawerKind.value === 'local' ? 'LOCAL_WIDTH' : 'DEFAULT_WIDTH'
  const hKey = cfgDrawerKind.value === 'local' ? 'LOCAL_HEIGHT' : 'DEFAULT_HEIGHT'
  const w = parseInt(cfgForm.value[wKey]) || 800
  const h = parseInt(cfgForm.value[hKey]) || 1280
  const negKey = cfgDrawerKind.value === 'local' ? 'LOCAL_NEGATIVE_PROMPT' : 'DEFAULT_NEGATIVE_PROMPT'
  const neg = cfgForm.value[negKey] || ''
  return [
    {
      '序号': 1,
      '正面提示词': '',
      '负面提示词': neg,
      '图片名称': '',
      '宽': w,
      '高': h,
      '比例': '9:16',
      '尺寸': w + '×' + h,
    },
  ]
}

const drawerJsonHighlighted = computed(() => {
  // 右侧显示当前编辑的参数（勾选关闭的不显示，编辑实时更新）
  return highlightJson(JSON.stringify(_buildDrawerJsonObj(), null, 2), activeJsonKey.value)
})



async function saveBridgeConfig() {
  cfgMsg.value = '保存中…'
  cfgBad.value = false
  // 勾选状态是前端 UI 概念（后端不存），存 localStorage 持久化
  try {
    localStorage.setItem('qq_cfg_enabled', JSON.stringify(cfgEnabled.value))
  } catch (_) { /* localStorage 满了等情况忽略 */ }
  try {
    const r = await fetch(BRIDGE_BASE + '/api/qq/config', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({updates: cfgForm.value})
    })
    const d = await r.json()
    cfgMsg.value = '已保存 ✓'
  } catch (e) {
    cfgMsg.value = '保存失败: ' + e.message
    cfgBad.value = true
  }
}



function onMaskClick() {
  if (cfgDrawerOpen.value) { cfgDrawerOpen.value = false; return }
  planImportOpen.value = false
}

// 关闭参数模板抽屉（旧模板 @click="closeCfgDrawer" 引用但从未定义——点遮罩抛 ReferenceError，2026-09-22 补齐）
function closeCfgDrawer() {
  cfgDrawerOpen.value = false
}

function openCfgDrawer(kind) {
  // 如果已经开着且方向相同，关闭
  if (cfgDrawerOpen.value && cfgDrawerKind.value === kind) {
    cfgDrawerOpen.value = false
    return
  }  // 如果已经开着但方向不同，先关再开（让动画流畅）
  if (cfgDrawerOpen.value && cfgDrawerKind.value !== kind) {
    cfgDrawerOpen.value = false
    setTimeout(() => {
      cfgDrawerKind.value = kind
      cfgDrawerDir.value = kind === 'local' ? 'left' : 'right'
      cfgDrawerOpen.value = true
    }, 250)
  } else {
    cfgDrawerKind.value = kind
    cfgDrawerDir.value = kind === 'local' ? 'left' : 'right'
    cfgDrawerOpen.value = true
    loadBridgeConfig()
  }
}

// 实时 JSON 预览：把当前表单转成计划模板格式
// 判断字段当前值是否生效
// 核心参数：宽高/张数/负面词/重绘幅度，不可关闭
function isCoreKey(key) {
  return ['DEFAULT_WIDTH','DEFAULT_HEIGHT','DEFAULT_COUNT','DEFAULT_NEGATIVE_PROMPT','DEFAULT_STRENGTH',
          'LOCAL_WIDTH','LOCAL_HEIGHT','LOCAL_NEGATIVE_PROMPT','LOCAL_STRENGTH'].includes(key)
}
function isCoreField(f) { return isCoreKey(f.key) }

function cfgFieldHint(f) {
  const v = cfgForm.value[f.key]
  const isNum = f.type === 'int' || f.type === 'float'
  if (isNum) {
    const n = parseFloat(v)
    if (n === 0) return '0=用默认'
    if (n >= 9999999) return '极大值=关闭'
  } else {
    if (!v || !String(v).trim()) return '空=用默认'
    if (String(v).trim() === 'none') return 'none=关闭'
  }
  return ''
}

// JSON 语法高亮
function highlightJson(json, activeKey) {
  let escaped = json
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const lines = escaped.split('\n')
  return lines.map(line => {
    let l = line
    // 语法高亮（用 class，颜色跟随主题）
    l = l.replace(/"([^"]+)":/g, '<span class="jk">"$1"</span>:')
    l = l.replace(/: "([^"]*)"/g, ': <span class="js">"$1"</span>')
    l = l.replace(/: (\d+\.?\d*)/g, ': <span class="jn">$1</span>')
    l = l.replace(/: (null)/g, ': <span class="jnl">$1</span>')
    // hover 联动：当前行包含 activeKey 时加高亮
    const on = activeKey && l.includes('"' + activeKey + '"')
    return '<span class="jline' + (on ? ' active' : '') + '">' + l + '</span>'
  }).join('\n')
}

function _buildDrawerJsonObj() {
  // 右侧预览和下载共用同一份 obj，保证所见即所得
  const obj = {}
  drawerFields.value.forEach(f => {
    if (cfgEnabled.value[f.key] === false) return
    obj[f.key] = cfgForm.value[f.key]
  })
  const ppKey = cfgDrawerKind.value === 'local' ? 'LOCAL_POSITIVE_PREFIX' : 'DEFAULT_POSITIVE_PREFIX'
  if (cfgForm.value[ppKey]) obj[ppKey] = cfgForm.value[ppKey]
  return obj
}

const drawerJsonPreview = computed(() => {
  return JSON.stringify(_buildDrawerJsonObj(), null, 2)
})

// 下载空模板（和右侧预览完全一致，所见即所得）
function downloadCfgJson() {
  const text = JSON.stringify(buildEmptyPlanTemplate(), null, 2)
  const blob = new Blob([text], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = '生图模板_' + new Date().toISOString().slice(0,10) + '.json'
  a.click()
  URL.revokeObjectURL(url)
  toast.success('空模板已下载，填好提示词后导入即可')
}

// 计划模板下载（旧抽屉脚部按钮引用但从未定义、点击即抛错——2026-09-22 补齐并向导步骤②共用）
function downloadEmptyPlanTemplate() {
  downloadCfgJson()
}

// 参数模板下载（bridge 配置对象 JSON，非计划文件；同样补齐旧抽屉脚部按钮缺失的定义）
function downloadDrawerTemplate() {
  const text = JSON.stringify(_buildDrawerJsonObj(), null, 2)
  const blob = new Blob([text], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = (cfgDrawerKind.value === 'local' ? '本地' : '在线') + '参数模板_' + new Date().toISOString().slice(0,10) + '.json'
  a.click()
  URL.revokeObjectURL(url)
  toast.success('参数模板已下载')
}

async function loadT2iConfig() {
  cfgLoading.value = true; cfgMsg.value = ''
  try {
    const r = await fetch(BRIDGE_BASE + '/api/qq/config')
    const data = await r.json()
    const groups = data.groups || []
    const g = groups.find(x => x.name && x.name.includes('生图参数'))
    if (g && g.items) {
      t2iConfigFields.value = g.items
      const form = {}
      const enabled = {}
      for (const it of g.items) {
        form[it.key] = it.value || ''
        // 核心字段默认启用不可关，其他字段有值才启用
        enabled[it.key] = isCoreKey(it.key) ? true : !!form[it.key]
      }
      cfgForm.value = form
      cfgEnabled.value = enabled
    }
  } catch (e) { cfgMsg.value = '加载失败：' + (e.message||e); cfgBad.value = true }
  finally { cfgLoading.value = false }
}
async function saveT2iConfig() {
  cfgMsg.value = '保存中…'; cfgBad.value = false
  try {
    const r = await fetch(BRIDGE_BASE + '/api/qq/config', {
      method: 'PUT', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({updates: cfgForm.value})
    })
    const data = await r.json()
    if (data.errors && Object.keys(data.errors).length) {
      cfgMsg.value = '部分失败：' + Object.values(data.errors).join('; '); cfgBad.value = true
    } else {
      const r2 = (data.requires_restart||[]).length
      cfgMsg.value = r2 ? `已保存（${r2} 项需重启 bridge 生效）` : '已保存，立即生效'
    }
  } catch (e) { cfgMsg.value = '保存失败：' + (e.message||e); cfgBad.value = true }
}

// 编辑已保存的计划：拉取详情，把 json_text 填入粘贴框
async function editPlan(pl) {
  try {
    const res = await fetch('/api/qq/plans/' + pl.plan_id)
    const data = await res.json()
    if (data && data.ok && data.plan) {
      planPasteText.value = data.plan.json_text || ''
      toast.success('已加载「' + pl.name + '」到粘贴框，修改后点解析')
    } else {
      toast.error(data?.error || '加载失败')
    }
  } catch (e) {
    toast.error('加载失败：' + (e.message || e))
  }
}

// 下载已保存的计划为 JSON
function exportPlanById(pl) {
  const text = planText.value && plans.value.find(x => x.plan_id === pl.plan_id)
  // plan list 不含 json_text，需要拉取
  fetch('/api/qq/plans/' + pl.plan_id).then(r => r.json()).then(data => {
    if (data && data.ok && data.plan) {
      const blob = new Blob([data.plan.json_text || ''], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = (data.plan.name || 'plan') + '.json'
      a.click()
      URL.revokeObjectURL(url)
      toast.success('已下载')
    }
  }).catch(e => toast.error('下载失败：' + (e.message || e)))
}

async function runPlan() {
  if (planKind.value === 'upscale') return runUpscalePlan()
  if (!planFile.value && !planText.value) {
    planMsg.value = '请先选择或粘贴 JSON 计划'
    planBad.value = true
    return
  }
  if (!planItems.value.length) {
    planMsg.value = '没有可执行的任务'
    planBad.value = true
    return
  }
  const invalid = planItems.value.filter((x) => !x.valid)
  if (invalid.length) {
    planMsg.value = `有 ${invalid.length} 条缺少 正面提示词，请修正后重试`
    planBad.value = true
    return
  }
  planRunning.value = true
  planMsg.value = ''
  planBad.value = false
  try {
    const res = await qqQueueBatch(applyT2iTemplate(planText.value), planChannel.value,
      (planFile.value && planFile.value.name) || defaultBatchName('t2i', planItems.value.length))
    if (res.ok) {
      const rej = res.rejected || 0
      planMsg.value = `已下发 ${res.accepted} 条（共 ${res.total}${rej ? ` · ${rej} 条被拒` : ''}），可在下方「排队中 / 运行中」等页签查看进度`
      planBad.value = false
      await refresh()
      view.value = 'queued'
    } else {
      planMsg.value = res.error || '下发失败'
      planBad.value = true
    }
  } catch (e) {
    planMsg.value = '下发失败：' + (e.message || e)
    planBad.value = true
  } finally {
    planRunning.value = false
  }
}

// ---- 计划管理（2026-09-12 新增）----
function shortId(id) { return String(id || '').slice(0, 6) }
// 未命名时的默认计划名（「计划名称」列不再空白）
function defaultBatchName(kind, n) {
  const d = new Date()
  const stamp = `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
  return kind === 'upscale' ? `图片批量放大 ${n} 张 · ${stamp}` : `生图计划 ${n} 条 · ${stamp}`
}
// 日期列专用（紧凑、可读，不带「今天/昨天」等相对词，便于横向对比时间轴）
function fmtDT(ts) {
  const t = Number(ts) || 0
  if (!t) return '—'
  const d = new Date(t * 1000)
  const ymd = d.getFullYear() === new Date().getFullYear()
    ? `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
    : `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
  return `${ymd} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}
function planCountOf(p) {
  try {
    const arr = JSON.parse(p.json_text || '[]')
    return Array.isArray(arr) ? arr.length : 0
  } catch (_) { return 0 }
}
// 计划用的模板：从 json_text 首个条目取「模板」字段（生图/放大计划都写这个键），
// 再从已加载的模板列表反查名字。没有 → 默认模板。
function templateNameOf(tid) {
  if (!tid) return ''
  const all = [...t2iTplOptions.value, ...upTemplates.value]
  const hit = all.find((t) => t.id === tid)
  return hit ? hit.name : ('模板 ' + tid)
}
function planTemplateName(p) {
  let tid = ''
  try {
    const arr = JSON.parse(p.json_text || '[]')
    if (Array.isArray(arr) && arr[0] && typeof arr[0] === 'object') tid = arr[0]['模板'] || ''
  } catch (_) { /* 忽略 */ }
  if (!tid) return p.channel === 'online' ? '默认（云端模板）' : '默认（QQ 默认模板）'
  return templateNameOf(tid)
}
// 预计执行时长（约）：N 条 × 单条基准（本机实测均速，本地 ComfyUI 通常串行）。
// 标注「约」——精确值取决于队列并发与当时负载，这里给量级参考。
function planEta(p) {
  const n = planCountOf(p)
  if (!n) return ''
  const sec = p.channel === 'online' ? 35 : (p.kind === 'upscale' ? 30 : 90)
  const total = Math.round(n * sec / 60)
  if (total < 1) return '约 <1 分钟'
  if (total < 60) return `约 ${total} 分钟`
  const h = Math.floor(total / 60), m = total % 60
  return `约 ${h} 小时${m ? ' ' + m + ' 分' : ''}`
}

// 展开草稿计划明细（openKey 已由 toggleCard 置好；本函数只负责「确保详情可显示」）。
// 旧版 togglePlanExpand 自带展开/折叠切换语义，与 openKey 驱动的展开收起冲突：
// 已加载过数据的计划再次展开时误入「折叠」分支——把缓存删掉且不重新拉取，
// 此时 openKey 已指向该卡 → 明细永远停在「加载中…」（2026-09-22 用户实测第 1/3 次复现）。
// 现改为纯「确保已加载」：有缓存直接展示，无缓存才拉取；失败不落缓存（下次展开自动重试）。
function openPlanDetail(planId) {
  if (!Array.isArray(expandedPlans.value[planId])) {
    expandedPlans.value = { ...expandedPlans.value, [planId]: null }   // null = 加载中
    loadPlanDetail(planId)
  }
}

// 加载计划详情（复用 qqPlanGet：带显式超时；失败落到错误态而非永久「加载中…」）
async function loadPlanDetail(planId) {
  try {
    const data = await qqPlanGet(planId)
    const planData = data.plan || data
    const items = parsePlanData(JSON.parse(planData.json_text || '[]'))
    // 更新 expandedPlans 中的详情数据
    expandedPlans.value = { ...expandedPlans.value, [planId]: items }
    detailError.value = ''
  } catch (e) {
    // 失败不落缓存（删 key）：本次由 detailError + 重试按钮结束加载态，下次展开自动重新拉取
    const next = { ...expandedPlans.value }
    delete next[planId]
    expandedPlans.value = next
    detailError.value = '计划明细加载失败：' + (e && e.message ? e.message : e)
    console.error('加载计划详情失败:', e)
  }
}

// 选择子计划，右侧显示详情
function selectSubPlan(item) {
  // 把子计划数据转换成和任务一样的格式，方便右侧显示
  selected.value = {
    seq: item.index,
    job_id: 'subplan_' + item.index,
    state: 'pending',
    prompt: item.prompt,
    negativePrompt: item.negativePrompt,
    width: item.width,
    height: item.height,
    ratio: item.ratio,
    size: item.size,
    name: item.name,
    raw: item.raw
  }
}

// 明细行选中高亮判定：批次行按 job_id（兜底 seq）比对；草稿行按 selectSubPlan 生成的 'subplan_'+index 比对
function isLineSelected(it) {
  const s = selected.value
  if (!s) return false
  if (it.kind === 'batch') {
    const idA = s.job_id || (s.seq != null ? String(s.seq) : '')
    const idB = it.raw && (it.raw.job_id || (it.raw.seq != null ? String(it.raw.seq) : ''))
    return !!idA && !!idB && idA === idB
  }
  return String(s.job_id || '') === 'subplan_' + it.index
}
// 右侧详情展示的模板名称：草稿子计划取 raw['模板']，批次任务取 params.template_id（select() 已解析）
const selectedTemplateName = computed(() => {
  const s = selected.value
  if (!s) return ''
  const rawTid = s.raw && typeof s.raw === 'object'
    ? (s.raw['模板'] || s.raw.template_id || s.raw.template || '')
    : ''
  const tid = s.template_id || s.template || rawTid
  return tid ? templateNameOf(String(tid)) : ''
})

// 单独下发子计划
function runSingleSubPlan(planId, idx) {
  toast.info('子计划下发功能开发中')
}

// 选择计划，右侧显示详情
async function selectPlan(p) {
  selectedPlan.value = p
  // 加载计划详情
  if (!planDetails.value[p.plan_id]) {
    try {
      const res = await fetch(BRIDGE_BASE + '/api/qq/plans/' + p.plan_id)
      const data = await res.json()
      const planData = data.plan || data
      const items = parsePlanData(JSON.parse(planData.json_text || '[]'))
      planDetails.value = { ...planDetails.value, [p.plan_id]: items }
    } catch (e) {
      console.error('加载计划详情失败:', e)
    }
  }
}

async function loadPlans() {
  const [b, p] = await Promise.all([qqBatchList().catch(() => null), qqPlanList().catch(() => null)])
  if (b && b.ok) batches.value = b.items || []
  if (p && p.ok) plans.value = p.items || []
}
// 拉取某个计划/任务组的明细（单条任务组后端已随列表返回 job，免二次请求）
async function loadGroupDetail(g) {
  if (!g) return
  if (g.kind === 'single') {
    batchDetail.value = { ok: true, total: 1, items: g.job ? [g.job] : [] }
    detailError.value = ''
    if (g.job) select(g.job)
    return
  }
  try {
    const d = await qqBatchDetail(g.batch_id)
    if (d && d.ok) { batchDetail.value = d; detailError.value = '' }
    else detailError.value = '明细加载失败：' + ((d && d.error) || '未知错误')
  } catch (e) {
    // 失败必须落到错误态（含 30s 超时），否则明细区永远停在「加载中…」
    detailError.value = '明细加载失败：' + (e && e.message ? e.message : e)
  }
}
// 轮询刷新「当前展开计划」的明细（不改变展开状态）
async function reloadOpenGroup() {
  const key = openKey.value
  if (!key || key.startsWith('p:')) return
  const g = groups.value.find((x) => x.key === key)
  if (!g) return
  await loadGroupDetail(g)
}
// 兼容：按 batch_id 直接展开（右栏操作后回填 / 老计划卡片跳转用）
async function openBatch(id) {
  const g = groups.value.find((x) => x.batch_id === id)
  if (g) {
    view.value = g.bucket
    openKey.value = g.key
    batchDetail.value = null
    detailError.value = ''
    await loadGroupDetail(g)
    return
  }
  openKey.value = 'b:' + id
  batchDetail.value = null
  detailError.value = ''
  try {
    const d = await qqBatchDetail(id)
    if (d && d.ok) batchDetail.value = d
    else detailError.value = '明细加载失败：' + ((d && d.error) || '未知错误')
  } catch (e) { detailError.value = '明细加载失败：' + (e && e.message ? e.message : e) }
}
// 从计划卡片点「已执行」标记跳转查看上次计划（切到对应状态页签并展开明细）
function gotoRun(bid) {
  const g = groups.value.find((x) => x.batch_id === bid)
  if (g) view.value = g.bucket            // 切到它所属的状态页签，避免「点了找不到」
  openBatch(bid)
}
async function doPlanSave() {
  // 取当前「任务计划」区的草稿：生图计划用文件文本，放大计划用已选图片拼装
  let text = ''
  let channel = planChannel.value
  let name = ''
  if (planKind.value === 't2i') {
    if (!planText.value) { planMsg.value = '请先选择 JSON 计划文件'; planBad.value = true; return }
    text = applyT2iTemplate(planText.value)      // 草稿也带上所选模板，复用时不丢
    name = (planFile.value && planFile.value.name) || '生图计划'
  } else {
    if (!upPlanItems.value.length) { planMsg.value = '请先从历史选择要放大的图片'; planBad.value = true; return }
    const items = upPlanItems.value.map((it, i) => {
      const o = { 序号: i + 1, 类型: '放大', 图片名称: it.name, 图片: it.rel, 倍数: upScale.value }
      if (upTemplateId.value) o['模板'] = upTemplateId.value
      return o
    })
    text = JSON.stringify(items)
    name = '图片批量放大'
    channel = 'local'
  }
  planSaving.value = true
  try {
    const res = await qqPlanSave(name, channel, text)
    if (res.ok) {
      planMsg.value = '已存为计划草稿，可在「计划」Tab 一键下发'
      planBad.value = false
      await loadPlans()
    } else { planMsg.value = res.error || '保存失败'; planBad.value = true }
  } catch (e) {
    planMsg.value = '保存失败：' + (e.message || e)
    planBad.value = true
  } finally {
    planSaving.value = false
  }
}
async function doPlanRun(id) {
  try {
    const res = await qqPlanRun(id)
    if (res.ok) {
      toast.success(`已下发计划（${res.accepted || res.total || ''} 条）`)
      await loadPlans()
      view.value = 'queued'      // 新计划刚入队 → 默认落在「排队中」页签
    } else toast.error(res.error || '下发失败')
  } catch (e) {
    toast.error('下发失败：' + (e.message || e))
  }
}
async function doPlanDelete(id) {
  try {
    const res = await qqPlanDelete(id)
    if (res.ok) plans.value = plans.value.filter((p) => p.plan_id !== id)
    else toast.error(res.error || '删除失败')
  } catch (e) {
    toast.error('删除失败：' + (e.message || e))
  }
}

// ---- 计划定时执行（2026-09-13）----
// 所有时间在前后端之间一律用「Unix 秒」传递，界面用 datetime-local（本机时区）呈现，
// 避免服务器/浏览器时区不一致导致定时漂移。
function pad2(n) { return String(n).padStart(2, '0') }
function tsToInput(ts) {
  const d = new Date((Number(ts) || 0) * 1000)
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}
function inputToTs(s) {
  if (!s) return 0
  const t = new Date(s).getTime()      // 无时区的 ISO 日期时间 → 按本机时区解析
  return Number.isNaN(t) ? 0 : Math.round(t / 1000)
}
const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
// 执行时间的可读呈现：今天 / 明天 / 周X，跨年带年份，避免「说不清啥时候」
function fmtTs(ts) {
  const t = Number(ts) || 0
  if (!t) return '未设定'
  const d = new Date(t * 1000)
  const now = new Date()
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const dayDiff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - startToday) / 86400000)
  const hm = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
  const sameYear = d.getFullYear() === now.getFullYear()
  const md = sameYear ? `${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}` : `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
  const rel = dayDiff === 0 ? '今天' : dayDiff === 1 ? '明天' : dayDiff === 2 ? '后天'
    : dayDiff === -1 ? '昨天' : WEEK[d.getDay()]
  return `${md} ${WEEK[d.getDay()]} ${hm}（${rel}）`
}
function openSched(p) {
  schedPlan.value = p
  schedErr.value = ''
  // 计划自有定时设置优先；否则回落到上次记忆（下拉框记忆）
  schedRepeat.value = p.schedule_repeat || tcSel.schedRepeat
  // 初始化执行模板：取计划首个条目的「模板」字段；空/缺省即默认
  let tid = ''
  try {
    const arr = JSON.parse(p.json_text || '[]')
    if (Array.isArray(arr) && arr[0] && typeof arr[0] === 'object') tid = arr[0]['模板'] || ''
  } catch (_) { /* 忽略 */ }
  // 计划首个条目的「模板」优先；否则回落到上次记忆（下拉框记忆）
  schedTemplateId.value = tid || tcSel.schedTemplateId
  // 已定时 → 回填原时刻；否则默认 10 分钟后
  const base = (p.schedule_enabled && p.schedule_at)
    ? Number(p.schedule_at)
    : Math.floor(Date.now() / 1000) + 600
  schedAt.value = tsToInput(base)
  schedOpen.value = true
  nextTick(() => { try { schedMaskRef.value && schedMaskRef.value.focus() } catch { /* 忽略聚焦失败 */ } })
}
function closeSched() {
  schedOpen.value = false
  schedPlan.value = null
  schedErr.value = ''
}
function quickSched(min, kind) {
  const now = new Date()
  if (kind === 'tomorrow') {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 9, 0, 0)
    schedAt.value = tsToInput(Math.floor(d.getTime() / 1000))
    return
  }
  schedAt.value = tsToInput(Math.floor((now.getTime() + Number(min) * 60000) / 1000))
}
async function saveSched() {
  if (!schedPlan.value || schedBusy.value) return
  const at = inputToTs(schedAt.value)
  if (!at) { schedErr.value = '请选择执行时间'; return }
  if (at <= Math.floor(Date.now() / 1000)) { schedErr.value = '执行时间必须晚于当前时间'; return }
  schedBusy.value = true
  schedErr.value = ''
  try {
    const res = await qqPlanSchedule(schedPlan.value.plan_id,
      { scheduleAt: at, repeat: schedRepeat.value, enabled: true, templateId: schedTemplateId.value })
    if (res.ok) {
      toast.success(`已设定定时：${fmtTs(at)}${schedRepeat.value === 'daily' ? '（每天）' : '（一次）'}`)
      closeSched()
      await loadPlans()
    } else {
      schedErr.value = res.error || '保存失败'
    }
  } catch (e) {
    schedErr.value = '保存失败：' + (e.message || e)
  } finally {
    schedBusy.value = false
  }
}
async function clearSched() {
  if (!schedPlan.value || schedBusy.value) return
  schedBusy.value = true
  schedErr.value = ''
  try {
    const res = await qqPlanSchedule(schedPlan.value.plan_id, { enabled: false })
    if (res.ok) {
      toast.success('已取消定时')
      closeSched()
      await loadPlans()
    } else {
      schedErr.value = res.error || '取消失败'
    }
  } catch (e) {
    schedErr.value = '取消失败：' + (e.message || e)
  } finally {
    schedBusy.value = false
  }
}
async function doBatchCancel(id) {
  try {
    const res = await qqBatchCancel(id)
    if (res.ok) { toast.success(`已暂停（取消 ${res.canceled || 0} 条剩余）`); await loadPlans() }
    else toast.error(res.error || '暂停失败')
  } catch (e) {
    toast.error('暂停失败：' + (e.message || e))
  }
}
async function doBatchResume(id) {
  try {
    const res = await qqBatchResume(id)
    if (res.ok) { toast.success(`已恢复（${res.resumed || 0} 条重新入队）`); await loadPlans() }
    else toast.error(res.error || '恢复失败')
  } catch (e) {
    toast.error('恢复失败：' + (e.message || e))
  }
}
// 批次内单条任务紧急取消（运行中/排队均可；运行中会调平台 stop 释放显存）
async function doCancelItem(id) {
  try {
    const r = await qqQueueCancel(id)
    if (r.ok) { toast.success('已取消该任务（平台侧停止）'); await loadPlans(); await reloadOpenGroup() }
    else toast.error(r.error || '取消失败')
  } catch (e) {
    toast.error('取消失败：' + (e.message || e))
  }
}
// 计划内失败任务批量重试（重新入队，自动续跑）；g 为计划聚合对象
async function doBatchRetryFailed(g) {
  const id = (g && g.batch_id) || g
  if (!id) return
  try {
    const r = await qqBatchRetryFailed(id)
    if (r.ok) { toast.success(`已重新入队 ${r.retried || 0} 条失败任务`); await loadPlans(); await reloadOpenGroup() }
    else toast.error(r.error || '重试失败')
  } catch (e) {
    toast.error('重试失败：' + (e.message || e))
  }
}
// 单条失败任务重试
async function doRetryItem(id) {
  try {
    const r = await qqQueueRetry(id)
    if (r.ok) { toast.success('已重新入队，将自动重试'); await loadPlans(); await reloadOpenGroup() }
    else toast.error(r.error || '重试失败')
  } catch (e) {
    toast.error('重试失败：' + (e.message || e))
  }
}

// 用相同参数重新入队（无论之前成功/失败/取消）
async function doRerunItem(it) {
  try {
    const params = { ...(it.params || {}) }
    const r = await qqQueueSubmit({ prompt: it.prompt, params })
    if (r.ok) { toast.success('已重新入队 · 第 ' + r.position + ' 位'); await refresh() }
    else toast.error(r.error || '重跑失败')
  } catch (e) {
    toast.error('重跑失败：' + (e.message || e))
  }
}

// 跳转到文生图页面，把这条任务的提示词和参数带过去
function jumpToTxt2Img(it) {
  try {
    const payload = {
      prompt: it.prompt || '',
      params: it.params || {},
      source: 'qq-bridge',
    }
    sessionStorage.setItem('txt2img_prefill', JSON.stringify(payload))
    router.push('/txt2img')
  } catch (e) {
    toast.error('跳转失败：' + (e.message || e))
  }
}

// ---- 图片批量放大：选择器 + 下发（2026-09-12）----
function fmtSize(b) {
  if (b == null) return ''
  const mb = b / 1048576
  return mb >= 1 ? mb.toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB'
}

function kindLabel(t) {
  if (t === 't2i_local') return '文生图'
  if (t === 't2i_online') return '云端'
  if (t === 'comic') return '漫画'
  if (t && t.startsWith('i2i')) return '图生图'
  return t || '其他'
}

async function loadPicker(reset) {
  if (reset) {
    pickerPage.value = 0
    pickerItems.value = []
    pickerHasMore.value = false
  }
  pickerLoading.value = true
  pickerError.value = ''
  try {
    const page = pickerPage.value + 1
    const r = await t2iHistory(page, PICKER_PAGE_SIZE, '', '', '', filters.kind)
    const flat = []
    for (const t of (r.items || [])) {
      const imgs = Array.isArray(t.images) ? t.images : []
      imgs.forEach((im, k) => {
        const u = typeof im === 'string' ? im : (im && im.url) || ''
        if (!u) return
        flat.push({
          key: (t.task_id || 't') + '-' + k,
          rel: u,                       // 相对路径，原样下发（bridge 侧拼主项目地址）
          url: absUrl(u),
          name: (t.prompt || '无描述').slice(0, 24),
          prompt: t.prompt || '',
          w: (typeof im === 'object' && im.width) || t.params?.width || null,
          h: (typeof im === 'object' && im.height) || t.params?.height || null,
          size: (typeof im === 'object' && im.size_bytes != null) ? im.size_bytes : null,
          created: t.created_at || '',
          kindLabel: kindLabel(t.type),
        })
      })
    }
    pickerItems.value = pickerItems.value.concat(flat)
    pickerPage.value = page
    pickerHasMore.value = !!(r.pagination && r.pagination.has_next)
  } catch (e) {
    pickerError.value = '拉取历史失败：' + (e.message || e)
  } finally {
    pickerLoading.value = false
  }
}

function openPicker() {
  pickerOpen.value = true
  if (!pickerItems.value.length) loadPicker(true)
  nextTick(() => { try { pkMaskRef.value && pkMaskRef.value.focus() } catch { /* 忽略聚焦失败 */ } })
}

function closePicker() { pickerOpen.value = false }

const filteredPicker = computed(() => {
  const f = filters
  const now = new Date()
  let minTs = -Infinity
  let maxTs = Infinity
  if (f.date === 'today') { const d = new Date(now); d.setHours(0, 0, 0, 0); minTs = d.getTime() }
  else if (f.date === '3d') minTs = now.getTime() - 3 * 86400000
  else if (f.date === '7d') minTs = now.getTime() - 7 * 86400000
  else if (f.date === 'custom') {
    if (f.dateFrom) minTs = new Date(f.dateFrom + 'T00:00:00').getTime()
    if (f.dateTo) maxTs = new Date(f.dateTo + 'T23:59:59').getTime()
  }
  const sMin = parseFloat(f.sizeMin) * 1048576   // NaN = 未启用
  const sMax = parseFloat(f.sizeMax) * 1048576
  const wMin = parseInt(f.wMin) || 0
  const hMin = parseInt(f.hMin) || 0
  const kw = (f.kw || '').trim().toLowerCase()
  return pickerItems.value.filter((it) => {
    const ts = it.created ? new Date(String(it.created).replace(' ', 'T')).getTime() : NaN
    if (!isNaN(minTs) && !isNaN(ts) && ts < minTs) return false
    if (!isNaN(maxTs) && !isNaN(ts) && ts > maxTs) return false
    if (!isNaN(sMin) && (it.size == null || it.size < sMin)) return false
    if (!isNaN(sMax) && (it.size == null || it.size > sMax)) return false
    if (wMin && !(it.w >= wMin)) return false
    if (hMin && !(it.h >= hMin)) return false
    if (kw && !(it.prompt || '').toLowerCase().includes(kw)) return false
    return true
  })
})

function onCellClick(it, ev) {
  const keys = filteredPicker.value.map((x) => x.key)
  // Shift+单击：从锚点连选到当前（Google Photos / 文件管理器惯例）
  if (ev.shiftKey && anchorKey.value) {
    const a = keys.indexOf(anchorKey.value)
    const b = keys.indexOf(it.key)
    if (a >= 0 && b >= 0) {
      const s = Math.min(a, b)
      const e = Math.max(a, b)
      const nxt = new Set(picked.value)
      for (let i = s; i <= e; i++) nxt.add(keys[i])
      picked.value = nxt
      return
    }
  }
  const nxt = new Set(picked.value)
  if (nxt.has(it.key)) nxt.delete(it.key)
  else nxt.add(it.key)
  picked.value = nxt
  anchorKey.value = it.key
}

function selectFiltered() {
  picked.value = new Set(filteredPicker.value.map((x) => x.key))
}

function clearPicked() { picked.value = new Set() }

function onPkKeydown(e) {
  if (e.key === 'Escape') { closePicker(); return }
  // Ctrl/Cmd+A：全选筛选结果（焦点在输入框里时不劫持）
  if ((e.ctrlKey || e.metaKey) && (e.key === 'a' || e.key === 'A')) {
    const tag = (e.target && e.target.tagName) || ''
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return
    e.preventDefault()
    selectFiltered()
  }
}

function confirmPicker() {
  const inSet = picked.value
  upPlanItems.value = pickerItems.value.filter((x) => inSet.has(x.key))
  pickerOpen.value = false
  planMsg.value = ''
  planBad.value = false
}

async function loadUpTemplates() {
  try {
    const r = await t2iTemplatesList()
    // 只列「能用于放大」的模板：导入的 ComfyUI 工作流（mode=custom）且**含 LoadImage 节点**——
    // 文生图模板（EmptyLatentImage）没有图入，送 /t2i/edit 会直接报缺 LoadImage（2026-09-12 修正误列）
    upTemplates.value = (r.templates || []).filter((t) => {
      if (t.mode !== 'custom') return false
      const ns = Array.isArray(t.node_summary) ? t.node_summary : []
      return ns.some((n) => n && n.class_type === 'LoadImage')
    })
    // 当前选中项被过滤掉（模板被删/不再适用）→ 回落到默认，避免下发一个废模板
    if (upTemplateId.value && !upTemplates.value.some((t) => t.id === upTemplateId.value)) {
      upTemplateId.value = ''
    }
  } catch (e) {
    upTemplates.value = []
  }
}

async function loadT2iTemplates() {
  try {
    const r = await t2iTemplatesList()
    // 与放大模板互补：**排除含 LoadImage 的工作流**（那是图生图/放大用的，有图入），
    // 其余（内置模板 + 导入的文生图工作流）才适合批量文生图。
    t2iTplOptions.value = (r.templates || []).filter((t) => {
      const ns = Array.isArray(t.node_summary) ? t.node_summary : []
      return !ns.some((n) => n && n.class_type === 'LoadImage')
    })
    if (t2iTemplateId.value && !t2iTplOptions.value.some((t) => t.id === t2iTemplateId.value)) {
      t2iTemplateId.value = ''
    }
  } catch (e) {
    t2iTplOptions.value = []
  }
}

// 把选中的生图模板注入计划 JSON 的每一项（计划文件是 JSON 数组，与后端约定一致）
function applyT2iTemplate(text) {
  if (!t2iTemplateId.value || !text) return text
  try {
    const arr = JSON.parse(text)
    if (!Array.isArray(arr)) return text
    for (const o of arr) {
      if (o && typeof o === 'object') o['模板'] = t2iTemplateId.value
    }
    return JSON.stringify(arr)
  } catch (_) {
    return text          // 解析失败就原样提交，由后端给出明确报错
  }
}

async function runUpscalePlan() {
  if (!upPlanItems.value.length) {
    planMsg.value = '请先从历史选择要放大的图片'
    planBad.value = true
    return
  }
  planRunning.value = true
  planMsg.value = ''
  planBad.value = false
  try {
    const items = upPlanItems.value.map((it, i) => {
      const o = {
        序号: i + 1,
        类型: '放大',
        图片名称: it.name,
        图片: it.rel,
        倍数: upScale.value,
      }
      if (upTemplateId.value) o['模板'] = upTemplateId.value
      return o
    })
    const res = await qqQueueBatch(JSON.stringify(items), 'local', defaultBatchName('upscale', items.length))
    if (res.ok) {
      const rej = res.rejected || 0
      planMsg.value = `已下发 ${res.accepted} 张放大（共 ${res.total}${rej ? ` · ${rej} 张被拒` : ''}），本地 ComfyUI 依次执行`
      planBad.value = false
      upPlanItems.value = []
      await refresh()
      view.value = 'queued'
    } else {
      planMsg.value = res.error || '下发失败'
      planBad.value = true
    }
  } catch (e) {
    planMsg.value = '下发失败：' + (e.message || e)
    planBad.value = true
  } finally {
    planRunning.value = false
  }
}

// 类型切换改变服务端拉取范围（type_prefix），其余筛选均为客户端过滤
watch(() => filters.kind, () => { if (pickerOpen.value) loadPicker(true) })

// 切到放大计划时惰性拉一次模板列表
watch(planKind, (k) => { if (k === 'upscale' && !upTemplates.value.length) loadUpTemplates() })
// 生图计划（仅本地通道有模板概念）惰性拉一次可选模板。
// 必须 immediate:true —— 页面一打开就是「生图计划 + 本地 ComfyUI」这两个**初始值**，
// watch 只在变化时触发，不加 immediate 就永远不会调接口 → 下拉空（2026-09-13 实测踩坑）。
watch([planKind, planChannel], ([k, c]) => {
  if (k === 't2i' && c === 'local' && !t2iTplOptions.value.length) loadT2iTemplates()
}, { immediate: true })
// 切到「计划」Tab 时立即拉取批次/草稿（轮询也会在 plans 视图下持续刷新）
watch(view, (v) => { if (v === 'plans') loadPlans() })

// 键盘监听挂 document（点卡片后焦点落 body，绑在遮罩上收不到）——弹窗开时启用
watch(pickerOpen, (open) => {
  if (open) document.addEventListener('keydown', onPkKeydown)
  else document.removeEventListener('keydown', onPkKeydown)
})

// 定时设置弹窗：Esc 关闭（同样挂 document——遮罩未必持有焦点）
function onSchedKeydown(e) { if (e.key === 'Escape') closeSched() }
watch(schedOpen, (open) => {
  if (open) document.addEventListener('keydown', onSchedKeydown)
  else document.removeEventListener('keydown', onSchedKeydown)
})

// ---- 展示辅助 ----
const STATE_ZH = { queued: '排队中', running: '生成中', done: '已完成', failed: '失败', canceled: '已取消' }
const stateZh = (s) => STATE_ZH[s] || s || '—'
const stateCls = (s) => ({ queued: '', running: 'run', done: 'ok', failed: 'bad', canceled: 'off' }[s] || '')

// 参数行只展示「没有专用展示位」的剩余字段，避免与 负面框/正面框/尺寸/比例/预设尺寸/模板/图片名称 重复成一条长杂线
const PARAMS_DEDUP_KEYS = new Set([
  'negative', 'negative_prompt', '负面提示词', // 负面提示词框
  'prompt', '正面提示词', // 正面提示词框
  'ratio', 'aspect_ratio', '比例', // 比例行
  'width', 'height', '宽', '高', // 尺寸行
  'size', 'resolution', '尺寸', // 预设尺寸行
  'template_id', '模板', // 模板行
  'name', '图片名称', // 图片名称行
])
function fmtParams(p) {
  if (!p || typeof p !== 'object') return ''
  const zh = {
    channel: '通道', steps: '步数', count: '数量', style: '风格',
    seed: '种子', kind: '类型', image: '源图', scale: '倍数',
    model: '模型', duration: '时长', shot_type: '景别', camera_movement: '运镜',
  }
  return Object.entries(p)
    .filter(([k]) => !PARAMS_DEDUP_KEYS.has(k))
    .map(([k, v]) => `${zh[k] || k} ${v}`)
    .join(' · ')
}

function sourceIcon(scene, state) {
  if (state === 'running') return '⚡'
  if (state === 'done') return '✓'
  if (state === 'failed') return '✕'
  if (state === 'canceled') return '⊘'
  return scene === 'web' ? '🖥️' : '💬'
}

function absUrl(u) {
  const s = String(u || '').trim()
  if (!s) return ''
  if (s.startsWith('http://') || s.startsWith('https://') || s.startsWith('data:')) return s
  // 主项目静态资源根：/file?name=xxx 之类相对路径拼到 7788
  if (s.startsWith('/')) return 'http://127.0.0.1:7788' + s
  return s
}

// 大图打开时聚焦遮罩，保证 Esc 可关（keydown 绑在遮罩上，需先获得焦点）
watch(previewUrl, async (v) => {
  if (v) {
    await nextTick()
    try { maskRef.value && maskRef.value.focus() } catch { /* 忽略聚焦失败 */ }
  }
})

onMounted(() => {
  refresh()
  timer = setInterval(refresh, 5000)   // 5s 轮询，进度看板要跟手
})
onUnmounted(() => {
  if (timer) clearInterval(timer)      // OPS-01：临时资源必须释放
  timer = null
  document.removeEventListener('keydown', onPkKeydown)  // 选择器键盘监听同步摘除
  document.removeEventListener('keydown', onSchedKeydown)  // 定时弹窗监听同步摘除
})
</script>

<style scoped>
.qq-tc { display: flex; flex-direction: column; gap: 14px; min-height: 0; flex: 1; padding: 2px; overflow-y: auto; }

/* ---- 控件统一基底（任务中心自持，避免父组件样式漏传导致「原始按钮」）----
   所有按钮、文本框、下拉框在同一套 token 下收敛。 */
.qq-btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  border: 1px solid var(--line); border-radius: 9px; padding: 8px 16px;
  font-size: 13px; line-height: 1.3; cursor: pointer; background: var(--card-2); color: var(--txt);
  transition: .15s; white-space: nowrap;
}
.qq-btn:hover:not(:disabled) { border-color: var(--pur); color: var(--txt); }
.qq-btn:disabled { opacity: .45; cursor: not-allowed; }
.qq-btn.primary { background: var(--grad); color: #fff; border-color: transparent; font-weight: 700; }
.qq-btn.primary:hover:not(:disabled) { filter: brightness(1.06); }
.qq-btn.sm { padding: 5px 12px; font-size: 12px; border-radius: 8px; min-height: 28px; }
.qq-btn.danger { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); border-color: rgba(255,107,157,.45); background: rgba(255,107,157,.1); }
.qq-btn.danger:hover:not(:disabled) { background: rgba(255,107,157,.2); color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.qq-btn.ghost { background: transparent; }
.qq-btn.warn { color: color-mix(in srgb, var(--warn) 80%, var(--txt)); border-color: rgba(240,160,32,.4); background: rgba(240,160,32,.08); }
.qq-btn.warn:hover:not(:disabled) { background: rgba(240,160,32,.18); color: color-mix(in srgb, var(--warn) 80%, var(--txt)); }

.qq-input {
  width: 100%; background: var(--panel); border: 1px solid var(--line); color: var(--txt);
  border-radius: 8px; padding: 7px 10px; font-size: 13px; transition: .15s; min-width: 0;
}
.qq-input:focus { outline: none; border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2); }

/* ---- 页头 ---- */
.qtc-head {
  display: flex; align-items: flex-end; justify-content: space-between;
  padding: 2px 4px 6px; flex-shrink: 0;
}
.qtc-title {
  margin: 0; font-size: 20px; font-weight: 800; letter-spacing: -0.3px;
  background: var(--grad); -webkit-background-clip: text; background-clip: text; color: transparent;
}
.qtc-sub { margin: 4px 0 0; font-size: 12px; color: var(--sub); }

/* ---- 监控卡 ---- */
.tc-dash {
  display: flex; gap: 8px; flex-wrap: nowrap; align-items: stretch; flex-shrink: 0; overflow-x: auto;
  padding: 8px; border-radius: 12px;
  background: var(--panel); border: 1px solid var(--line);
  box-shadow: 0 8px 28px rgba(0,0,0,.22);
}
.tc-card {
  display: flex; flex-direction: column; gap: 3px; min-width: 102px; flex: 1;
  padding: 12px 14px; border-radius: 14px;
  background: linear-gradient(145deg, var(--card) 0%, color-mix(in srgb, var(--card) 92%, var(--txt)) 100%);
  border: 1px solid var(--line);
  box-shadow: inset 0 1px 0 color-mix(in srgb, var(--txt) 6%, transparent), 0 4px 14px rgba(0,0,0,.16);
  transition: transform .12s, border-color .12s, box-shadow .12s;
}
.tc-card:hover { transform: translateY(-1px); border-color: color-mix(in srgb, var(--pur) 35%, var(--line)); }
.tc-card.warn { border-color: rgba(255,107,157,.45); background: linear-gradient(145deg, rgba(255,77,141,.12), rgba(255,77,141,.05)); }
.tc-card.warn .tc-card-ico { filter: drop-shadow(0 0 6px rgba(255,77,141,.6)); }
.tc-card.on { border-color: rgba(138,92,255,.45); }
.tc-card.on .tc-card-ico { filter: drop-shadow(0 0 6px rgba(138,92,255,.55)); }
.tc-card-ico { font-size: 18px; line-height: 1; margin-bottom: 2px; }
.tc-card-val { font-size: 18px; font-weight: 700; line-height: 1.15; font-variant-numeric: tabular-nums; color: var(--txt); }
.tc-card-val.ok { color: var(--green); text-shadow: 0 0 14px rgba(61,220,132,.25); }
.tc-card-val.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); text-shadow: 0 0 14px rgba(255,77,141,.25); }
.tc-card-key { font-size: 11px; color: var(--sub); letter-spacing: .2px; }
.tc-refresh { margin-left: auto; align-self: center; }

.tc-err {
  padding: 9px 13px; border-radius: 11px; font-size: 12px;
  background: rgba(255,77,141,.1); border: 1px solid rgba(255,77,141,.35); color: color-mix(in srgb, var(--pink) 72%, var(--txt));
}

/* ---- 主体两栏 ---- */
.tc-body { display: flex; gap: 14px; min-height: 500px; flex: 1; }
@media (max-width: 1080px) { .tc-body { flex-direction: column; } }
.tc-col {
  display: flex; flex-direction: column; min-height: 0;
  background: var(--panel); border: 1px solid var(--line); border-radius: 18px;
  box-shadow: 0 10px 32px rgba(0,0,0,.2);
  overflow: hidden;
}
.tc-queue { flex: 1 1 46%; }
.tc-detail { flex: 1 1 54%; }
.tc-col-head {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 12px 16px; border-bottom: 1px solid var(--line);
  background: linear-gradient(180deg, color-mix(in srgb, var(--card) 70%, transparent) 0%, transparent 100%);
}
.tc-col-title { font-size: 14px; font-weight: 700; color: var(--txt); }
.tc-tabs { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.tc-tabs button {
  display: inline-flex; align-items: center; gap: 6px;
  border: 1px solid var(--line); background: transparent; color: var(--sub);
  border-radius: 999px; padding: 3px 6px 3px 12px; font-size: 12px; cursor: pointer; transition: .12s;
  min-height: 28px;
}
.tc-tabs button .cnt {
  font-size: 10.5px; font-weight: 700; line-height: 1; font-variant-numeric: tabular-nums;
  padding: 3px 7px; border-radius: 999px;
  background: color-mix(in srgb, var(--txt) 8%, transparent); color: var(--sub);
}
.tc-tabs button:hover { color: var(--txt); background: color-mix(in srgb, var(--txt) 4%, transparent); border-color: var(--pur); }
.tc-tabs button:hover .cnt { color: var(--txt); }
.tc-tabs button.on { background: var(--grad); color: #fff; border-color: transparent; font-weight: 700; box-shadow: 0 3px 12px rgba(90,118,227,.35); }
.tc-tabs button.on .cnt { background: rgba(255,255,255,.24); color: #fff; }

/* ---- 列表 ---- */
.tc-list { overflow-y: auto; padding: 8px; flex: 1; min-height: 0; }
.tc-item {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 11px; border-radius: 12px; cursor: pointer; transition: .12s;
  border: 1px solid transparent; margin-bottom: 5px;
  background: color-mix(in srgb, var(--card) 55%, transparent);
}
.tc-item:last-child { margin-bottom: 0; }
.tc-item:hover { background: var(--card); border-color: color-mix(in srgb, var(--txt) 12%, transparent); }
.tc-item.sel { background: rgba(138,92,255,.13); border-color: rgba(138,92,255,.5); box-shadow: 0 0 0 1px rgba(138,92,255,.1), 0 4px 16px rgba(138,92,255,.12); }
.tc-item.running { background: rgba(138,92,255,.1); border-color: rgba(138,92,255,.35); }
.tc-item-ico {
  flex: 0 0 32px; height: 32px; border-radius: 9px; font-size: 15px;
  display: grid; place-items: center; background: var(--card-2); border: 1px solid var(--line);
}
.tc-item-ico.run { background: rgba(138,92,255,.18); border-color: rgba(138,92,255,.4); }
.tc-item-ico.ok { background: rgba(61,220,132,.14); border-color: rgba(61,220,132,.4); color: var(--green); }
.tc-item-ico.bad { background: rgba(255,77,141,.14); border-color: rgba(255,77,141,.4); color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.tc-item-ico.off { background: rgba(139,147,167,.12); border-color: var(--line); color: var(--sub); }
.tc-item-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
.tc-item-prompt {
  font-size: 13px; color: var(--txt); font-weight: 500;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tc-item-meta { font-size: 11px; color: var(--sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tc-idx {
  flex: 0 0 22px; height: 22px; border-radius: 7px; font-size: 11px; font-weight: 700;
  display: grid; place-items: center; background: rgba(138,92,255,.15); color: color-mix(in srgb, var(--pur) 72%, var(--txt));
  font-variant-numeric: tabular-nums;
}
.tc-state {
  flex: 0 0 auto; font-size: 11px; padding: 3px 9px; border-radius: 999px;
  border: 1px solid var(--line); color: var(--sub); white-space: nowrap; background: color-mix(in srgb, var(--txt) 4%, transparent);
}
.tc-state.run { color: color-mix(in srgb, var(--pur) 72%, var(--txt)); border-color: rgba(138,92,255,.5); background: rgba(138,92,255,.14); box-shadow: 0 0 10px rgba(138,92,255,.12); }
.tc-state.ok { color: var(--green); border-color: rgba(61,220,132,.45); background: rgba(61,220,132,.1); }
.tc-state.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); border-color: rgba(255,77,141,.45); background: rgba(255,77,141,.1); }
.tc-state.off { color: var(--sub); border-color: var(--line); background: rgba(139,147,167,.08); }
.tc-progress {
  position: relative;
  height: 4px; border-radius: 999px; background: rgba(138,92,255,.12); overflow: hidden; margin-top: 4px;
}
/* 流光进度条：单向 linear 扫描，bar 从轨道左外平滑贯穿到右外后循环。
   两端都在轨道外（不可见），循环跳变发生在不可见区，消除「冲到一半停住又从头跑」的突兀感。 */
.tc-progress-bar {
  position: absolute; left: 0; top: 0;
  width: 36%; height: 100%; border-radius: 999px;
  background: linear-gradient(90deg, transparent 0%, var(--pur) 45%, #b49aff 55%, transparent 100%);
  animation: qtc-shimmer 1.7s linear infinite;
  box-shadow: 0 0 8px rgba(138,92,255,.45);
  will-change: transform;
}
@keyframes qtc-shimmer {
  0%   { transform: translateX(-150%); }
  100% { transform: translateX(300%); }
}
.tc-empty { text-align: center; color: var(--sub); font-size: 12px; padding: 36px 10px; }
.tc-empty.sm { padding: 18px 10px; }
.tc-empty-ico { font-size: 26px; margin-bottom: 8px; opacity: .8; }
.tc-more, .tc-all {
  display: block; width: 100%; margin-top: 8px; padding: 8px; text-align: center;
  font-size: 11.5px; color: var(--sub); background: transparent;
  border: 1px dashed var(--line); border-radius: 10px; cursor: pointer;
}
.tc-more:hover { color: var(--txt); border-color: var(--pur); background: rgba(138,92,255,.06); }
.tc-all { border: none; cursor: default; }

/* ---- 详情 ---- */
.tc-detail-ops { display: flex; gap: 7px; }
.tc-detail-body { overflow-y: auto; padding: 14px 16px; display: flex; flex-direction: column; gap: 12px; }
.tc-detail-card {
  padding: 13px 15px; border-radius: 14px;
  background: var(--card); border: 1px solid var(--line);
  box-shadow: inset 0 1px 0 color-mix(in srgb, var(--txt) 4%, transparent);
}
.tc-kv { display: flex; gap: 12px; font-size: 12px; align-items: center; padding: 4px 0; }
.tc-k { flex: 0 0 62px; color: var(--sub); }
.tc-v { flex: 1; min-width: 0; color: var(--txt); word-break: break-all; }
.tc-v.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.tc-prompt-box { margin-top: 2px; }
.tc-prompt {
  margin-top: 7px; padding: 11px 13px; border-radius: 11px; font-size: 13px; line-height: 1.65;
  background: var(--card-2); border: 1px solid var(--line); color: var(--txt);
  max-height: 160px; overflow-y: auto; white-space: pre-wrap; word-break: break-word;
}
.tc-preview { margin-top: 2px; }
.tc-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(118px, 1fr)); gap: 9px; margin-top: 8px; }
.tc-grid img {
  width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: 11px; cursor: zoom-in;
  border: 1px solid var(--line); transition: .14s; background: var(--card-2);
}
.tc-grid img:hover { transform: translateY(-2px); box-shadow: 0 6px 18px rgba(0,0,0,.45); border-color: var(--pur); }

/* ---- 生图计划 ---- */
.tc-plan {
  flex-shrink: 0; display: flex; flex-direction: column; gap: 10px;
  padding: 14px 16px;
  background: var(--panel); border: 1px solid var(--line); border-radius: 18px;
  box-shadow: 0 10px 32px rgba(0,0,0,.2);
}
.tc-plan-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
.tc-plan-title { font-size: 14px; font-weight: 800; color: var(--txt); }
.tc-plan-hint { font-size: 11.5px; color: var(--sub); }
.tc-plan-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.tc-plan-file {
  display: inline-flex; align-items: center; gap: 8px; cursor: pointer;
  padding: 0 12px; border-radius: 10px; font-size: 12.5px; color: var(--txt);
  background: var(--card); border: 1px dashed color-mix(in srgb, var(--pur) 45%, var(--line));
  transition: .12s; min-height: 34px;
}
.tc-plan-file:hover { border-color: var(--pur); background: rgba(138,92,255,.08); }
.tc-plan-file input[type=file] { display: none; }
.tc-plan-file-name { color: var(--sub); max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tc-plan-channels { display: flex; gap: 8px; }
.tc-radio {
  display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px;
  font-size: 12.5px; color: var(--sub); cursor: pointer; user-select: none;
  border: 1px solid var(--line); background: transparent; transition: .12s;
}
.tc-radio:hover { color: var(--txt); }
.tc-radio.on { background: var(--grad); color: #fff; border-color: transparent; font-weight: 700; box-shadow: 0 3px 12px rgba(90,118,227,.35); }
.tc-radio input { display: none; }
.tc-plan-go { margin-left: auto; min-width: 120px; }
.tc-plan-err { font-size: 12px; color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
/* t2i 计划条目预览样式已随主面板预览移除（2026-09-22 移入导入弹窗 .tc-import-items）；
   .tc-plan-preview / .tc-plan-prev-head 保留，放大计划缩略图预览仍在用 */
.tc-plan-preview { display: flex; flex-direction: column; gap: 6px; }
.tc-plan-prev-head { font-size: 12px; color: var(--sub); }
.tc-plan-prev-head .ok { color: var(--green); }
.tc-plan-prev-head .bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); margin-left: 6px; }
.tc-plan-msg { font-size: 12px; color: var(--green); }
.tc-plan-msg.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }

/* ---- 控件统一 token（2026-09-12 视觉整顿）----
   一套尺寸语言：行内控件 高34px / 圆角10px / 垂直居中；
   胶囊(999)与方角(6-8px)混用、按钮高矮不齐的问题全部收敛。 */
.tc-plan-row { align-items: center; }
.tc-plan-row .tc-radio {
  height: 34px; display: inline-flex; align-items: center; border-radius: 10px;
}
.tc-plan-row .tc-plan-file { min-height: 34px; border-radius: 10px; }
.tc-plan-row select.qq-input {
  height: 34px; padding: 0 10px; border-radius: 10px; box-sizing: border-box; line-height: 32px;
}
.tc-up-scale { flex: 0 0 auto; }
.tc-up-scale > span { display: none; } /* 说明并入下拉首项，去掉高出一截的外置小标签 */
.tc-plan-go { margin-left: auto; height: 34px; border-radius: 10px; min-width: 132px; }
.tc-refresh { height: 34px; border-radius: 10px; }
.tc-detail-ops .qq-btn { min-height: 28px; padding: 4px 12px; border-radius: 9px; }
/* 底部「下发任务」表单：select/input 同高同圆角，消除高高低低 */
.tc-form-row { align-items: center; }
.tc-form-row .qq-input {
  height: 34px; padding: 0 10px; border-radius: 10px; box-sizing: border-box; line-height: 32px;
}
.tc-go { height: 34px; border-radius: 10px; align-self: center; }
/* 选择器弹窗内控件同语言（稍紧凑：32px） */
.pk-filters { align-items: center; }
.pk-fi { height: 32px; border-radius: 9px; box-sizing: border-box; line-height: 30px; }
.pk-fi.pk-num, .pk-fi.pk-kw { line-height: 30px; }
.pk-bar .qq-btn { min-height: 30px; border-radius: 9px; }

/* ---- 大图遮罩 ---- */
.tc-mask {
  position: fixed; inset: 0; z-index: 3000; background: rgba(0,0,0,.88);
  display: flex; align-items: center; justify-content: center; outline: none;
  animation: tcMaskFade .2s ease;
}
@keyframes tcMaskFade { from { opacity: 0 } to { opacity: 1 } }
.tc-modal-wrap {
  display: flex; align-items: center; gap: 0;
}
.tc-import-box { flex-shrink: 0; position: relative; z-index: 2; }
.tc-mask img { max-width: 92vw; max-height: 92vh; object-fit: contain; border-radius: 12px; }
.tc-mask-close {
  position: absolute; top: 20px; right: 24px; width: 38px; height: 38px; padding: 0; border-radius: 50%;
  border: 1px solid rgba(255,255,255,.3); background: rgba(0,0,0,.5); color: #fff;
  font-size: 16px; cursor: pointer; transition: .12s;
  display: grid; place-items: center;
}
.tc-mask-close:hover { background: rgba(255,77,141,.75); border-color: rgba(255,77,141,.6); }

.tc-import-box {
  background: var(--card); border-radius: 12px; padding: 20px;
  width: 640px; max-width: 92vw; max-height: 80vh; overflow-y: auto;
  box-shadow: 0 8px 40px rgba(0,0,0,.4);
}
.tc-import-head { display:flex; justify-content:space-between; align-items:center; margin-bottom:16px; font-weight:600; font-size:16px; color: var(--text); }
.tc-import-sec { margin-bottom:16px; padding-bottom:16px; border-bottom:1px solid var(--border); }
.tc-import-sec:last-child { border-bottom:none; }
.tc-import-title { font-weight:600; margin-bottom:8px; font-size:14px; color: var(--text); }
.tc-import-row { display:flex; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap; }
.tc-import-hint { color: var(--text-dim); font-size:12px; }
.tc-drop-zone {
  border: 2px dashed var(--border); border-radius: 16px; padding: 40px 24px;
  text-align: center; transition: all .2s ease; cursor: pointer;
  background: color-mix(in srgb, var(--txt) 2%, transparent);
}
.tc-drop-zone:hover {
  border-color: var(--pur); background: color-mix(in srgb, var(--pur) 5%, transparent);
}
.tc-drop-zone.dragover {
  border-color: var(--pur); background: color-mix(in srgb, var(--pur) 12%, transparent);
  transform: scale(1.01);
}
.tc-drop-icon { 
  width: 48px; height: 48px; margin: 0 auto 16px; 
  color: var(--pur); opacity: 0.7;
}
.tc-drop-text { font-size: 15px; font-weight: 600; color: var(--text); margin-bottom: 6px; }
.tc-drop-sub { font-size: 12px; color: var(--text-dim); margin-bottom: 20px; }
.tc-drop-btn {
  display: inline-block; padding: 10px 24px; border-radius: 8px;
  background: var(--pur); color: #fff; font-size: 13px; font-weight: 500;
  cursor: pointer; transition: .2s;
}
.tc-drop-btn:hover { opacity: 0.9; transform: translateY(-1px); }
.tc-cfg-grid { display:grid; grid-template-columns:1fr 1fr; gap:6px 12px; margin-bottom:8px; }

/* ---- 计划导入弹窗（2026-09-22 简化：三区块自由布局，不强制步骤顺序）---- */
/* 2026-09-22 二次调整：弹窗整体不滚动——加宽横铺：① 参数模板通栏（字段自适应横向多列），
   ② 导入计划 / ③ 生成计划 并排横排；max-height 仅作小屏兜底，正常尺寸下不出滚动条。 */
.tc-wiz-box { width: 1120px; max-width: 94vw; max-height: 92vh; }
.tc-wiz-box .tc-cfg-grid { grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); }
.tc-wiz-box .tc-drop-zone { padding: 26px 20px; }
.tc-wiz-box .tc-drop-icon { width: 38px; height: 38px; margin: 0 auto 8px; }
.tc-wiz-box .tc-drop-sub { margin-bottom: 14px; }
.tc-wiz-bottom { display: flex; gap: 28px; align-items: stretch; }
.tc-wiz-bottom .tc-import-sec { margin-bottom: 0; padding-bottom: 0; border-bottom: none; }
.tc-wiz-bottom .tc-sec-import { flex: 1.2; min-width: 0; }
.tc-wiz-bottom .tc-sec-gen { flex: 1; min-width: 0; }
/* 导入条目预览（2026-09-22 三次调整）：导入的计划直接展示在弹窗里，不再只留一行绿字沉底；
   列表内部滚动，不撑高弹窗（整体仍无纵向滚动条） */
.tc-import-items {
  margin-top: 8px; max-height: 170px; overflow-y: auto;
  border: 1px solid var(--border); border-radius: 10px;
  background: color-mix(in srgb, var(--txt) 2%, transparent);
}
.tc-import-item {
  display: flex; align-items: center; gap: 8px; padding: 5px 10px;
  font-size: 12px; border-bottom: 1px solid var(--border);
}
.tc-import-item:last-child { border-bottom: none; }
.tc-import-item-idx { flex-shrink: 0; min-width: 24px; text-align: right; color: var(--text-dim); font-variant-numeric: tabular-nums; }
.tc-import-item-name { flex-shrink: 0; max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; color: var(--text); }
.tc-import-item-prompt { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-dim); }
.tc-import-item-tag { flex-shrink: 0; font-size: 11px; color: color-mix(in srgb, var(--green, #22c55e) 72%, var(--txt)); }
.tc-import-item.bad .tc-import-item-tag, .tc-import-item.bad .tc-import-item-prompt { color: #f55; }
/* 已导入后拖拽区收窄成"重新导入"小条，把空间让给条目预览 */
.tc-wiz-box .tc-drop-zone.mini { padding: 12px 16px; margin-top: 10px; }
.tc-wiz-box .tc-drop-zone.mini .tc-drop-icon { display: none; }
.tc-wiz-box .tc-drop-zone.mini .tc-drop-text { display: inline; margin: 0 6px 0 0; font-size: 12.5px; }
.tc-wiz-box .tc-drop-zone.mini .tc-drop-sub { display: none; }
.tc-wiz-box .tc-drop-zone.mini .qq-btn { min-height: 26px; padding: 2px 12px; }
/* 导入就绪后高亮 ③ 生成计划区块，引导下一步（存草稿 / 立即下发） */
.tc-sec-gen.ready {
  background: color-mix(in srgb, var(--pur) 7%, transparent);
  border: 1px solid color-mix(in srgb, var(--pur) 45%, var(--border));
  border-radius: 12px; padding: 10px 14px; margin: -11px -15px 0;
}
.tc-sec-gen.ready .tc-import-title { color: var(--pur); }
.tc-wiz-err { color:#f55; font-size:12.5px; margin-top:10px; }
.tc-wiz-ok { color: color-mix(in srgb, var(--green, #22c55e) 72%, var(--txt)); font-size:12.5px; margin-top:10px; }
.tc-wiz-ok.bad { color: color-mix(in srgb, #eab308 70%, var(--txt)); }
.tc-wiz-chip {
  font-size:12px; padding:5px 10px; border-radius:9px;
  background: color-mix(in srgb, var(--txt) 6%, transparent);
  border:1px solid var(--border); color:var(--text);
}
.tc-wiz-msg { font-size:12.5px; margin-top:10px; color: color-mix(in srgb, var(--green, #22c55e) 72%, var(--txt)); }
.tc-wiz-msg.bad { color:#f55; }

.tc-drawer {
  width: 0; height: 85vh; overflow: hidden; flex-shrink: 0;
  background: var(--card); display: flex; flex-direction: column;
  border-radius: 12px; opacity: 0;
  transition: width .35s cubic-bezier(.22,.9,.3,1), opacity .25s ease, margin .35s cubic-bezier(.22,.9,.3,1);
}
.tc-drawer.right { margin-left: 0; box-shadow: -8px 0 32px rgba(0,0,0,.3); }
.tc-drawer.left { margin-right: 0; box-shadow: 8px 0 32px rgba(0,0,0,.3); order: -1; }
.tc-drawer.open { width: 680px; max-width: 80vw; opacity: 1; }
.tc-drawer.right.open { margin-left: 12px; }
.tc-drawer.left.open { margin-right: 12px; }
.tc-drawer-head { display:flex; justify-content:space-between; align-items:center; padding:16px 20px; border-bottom:1px solid var(--border); font-weight:600; }
.tc-drawer-body { flex:1; display:flex; overflow:hidden; }
.tc-drawer-left { flex:1; overflow-y:auto; padding:16px; border-right:1px solid var(--border); }
.tc-drawer-right { flex:1; display:flex; flex-direction:column; }
.tc-drawer-right-head { padding:8px 16px; font-size:12px; color:var(--text-dim); border-bottom:1px solid var(--border); }
.tc-json-preview { flex:1; overflow:auto; padding:12px; margin:0; font-size:12px; font-family:monospace; white-space:pre-wrap; line-height:1.6; background:var(--card); color:var(--txt); border-radius:6px; }
.tc-json-edit { flex:1; padding:12px; margin:0; font-size:12px; font-family:monospace; white-space:pre; line-height:1.6; background:var(--card); color:var(--txt); border:1px solid var(--line); border-radius:6px; resize:none; outline:none; }
.tc-json-preview .jk { color:var(--jk,#7dd3fc); }
.tc-json-preview .js { color:var(--js,#86efac); }
.tc-json-preview .jn { color:var(--jn,#fbbf24); }
.tc-json-preview .jnl { color:var(--jnl,#f87171); }
.tc-json-preview .jline { display:block; border-radius:3px; padding:0 4px; margin:0 -4px; }
.tc-json-preview .jline.active { background:var(--card-2); box-shadow:inset 2px 0 0 var(--pur,#7c3aed); }
html.light .tc-json-preview { --jk:#2563eb; --js:#16a34a; --jn:#d97706; --jnl:#dc2626; }
.tc-cfg-hint { font-size:10px; margin-top:1px; color: var(--text-dim); }
.tc-cfg-head { display:flex; justify-content:space-between; align-items:center; }
.tc-cfg-switch { display:flex; align-items:center; gap:4px; cursor:pointer; font-size:10px; color:var(--text-dim); }
.tc-cfg-switch input { margin:0; width:12px; height:12px; }
.tc-cfg-switch-tag { white-space:nowrap; }
.tc-cfg-ta { resize:vertical; max-height:80px; }
.tc-cfg-hint:not(:empty)::before { content:''; }
.tc-drawer-foot { display:flex; align-items:center; gap:8px; padding:12px 16px; border-top:1px solid var(--border); }
.tc-cfg-row { display:flex; flex-direction:column; gap:2px; }
.tc-cfg-row.full { grid-column: 1 / -1; }
.tc-cfg-label { font-size:12px; color: var(--text-dim); }
.tc-cfg-input { font-size:13px; }
.tc-mgmt-row { display:flex; align-items:center; gap:6px; padding:6px 0; border-bottom:1px solid var(--border); }
.tc-mgmt-row:last-child { border-bottom:none; }
.tc-mgmt-name { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.tc-mgmt-meta { font-size:11px; color:var(--text-dim); }

/* ---- 计划类型 & 图片批量放大（2026-09-12）---- */
.tc-plan-kind { display: flex; gap: 8px; }
.tc-up-scale { flex: 0 0 148px; }
/* 生图模板下拉取不到模板时的提示（2026-09-13）*/
.tc-tpl-empty { flex: 0 0 auto; font-size: 11.5px; color: color-mix(in srgb, #eab308 72%, var(--txt)); white-space: nowrap; }
.tc-up-clear { margin-left: 10px; color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.tc-up-clear:hover { color: color-mix(in srgb, var(--pink) 78%, var(--txt)); }
.tc-up-list {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px;
  max-height: 210px; overflow-y: auto; padding: 6px; border-radius: 12px;
  background: var(--card-2); border: 1px solid var(--line);
}
.tc-up-item {
  position: relative; border-radius: 10px; overflow: hidden;
  border: 1px solid var(--line); background: var(--card);
}
.tc-up-item img { width: 100%; aspect-ratio: 1; object-fit: cover; display: block; }
.tc-up-idx {
  position: absolute; top: 5px; left: 5px; min-width: 20px; height: 20px; padding: 0 5px;
  border-radius: 7px; display: grid; place-items: center; font-size: 10.5px; font-weight: 700;
  background: rgba(138,92,255,.85); color: #fff; font-variant-numeric: tabular-nums;
}
.tc-up-name {
  display: block; font-size: 11px; color: var(--txt); padding: 5px 7px 1px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.tc-up-meta {
  display: block; font-size: 10.5px; color: var(--sub); padding: 0 7px 6px;
  font-variant-numeric: tabular-nums;
}
.tc-up-del {
  position: absolute; top: 4px; right: 4px; width: 20px; height: 20px; padding: 0; border-radius: 50%;
  background: rgba(0,0,0,.55); color: #fff; border: none; cursor: pointer; font-size: 11px;
  display: grid; place-items: center; transition: .12s;
}
.tc-up-del:hover { background: rgba(255,77,141,.85); }

/* ---- 图片选择器弹窗 ---- */
.pk-mask {
  position: fixed; inset: 0; z-index: 3200; background: rgba(0,0,0,.78);
  display: grid; place-items: center; outline: none;
}
.pk-dialog {
  width: min(1080px, 94vw); height: min(760px, 92vh);
  display: flex; flex-direction: column;
  background: var(--panel); border: 1px solid var(--line); border-radius: 18px;
  box-shadow: 0 24px 80px rgba(0,0,0,.5); overflow: hidden;
}
.pk-head {
  display: flex; justify-content: space-between; align-items: flex-start;
  padding: 14px 16px; border-bottom: 1px solid var(--line); flex-shrink: 0;
}
.pk-title { font-size: 15px; font-weight: 800; color: var(--txt); }
.pk-sub { font-size: 11.5px; color: var(--sub); margin-top: 3px; }
.pk-close {
  width: 30px; height: 30px; padding: 0; border-radius: 50%; border: 1px solid var(--line);
  background: transparent; color: var(--sub); cursor: pointer; transition: .12s;
  display: grid; place-items: center;
}
.pk-close:hover { color: var(--txt); border-color: rgba(255,77,141,.6); }
.pk-filters {
  display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 16px;
  border-bottom: 1px solid var(--line); align-items: center; flex-shrink: 0;
}
.pk-fi { width: auto; padding: 6px 10px; font-size: 12px; }
.pk-num { width: 96px; flex: 0 1 96px; }
.pk-date { width: 140px; }
.pk-kw { width: 150px; flex: 1 1 130px; }
.pk-grid {
  flex: 1; overflow-y: auto; display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  grid-auto-rows: 150px; /* 固定行高：aspect-ratio+img height:100% 存在轨道尺寸循环依赖，会让行坍缩、卡片相互重叠 */
  gap: 10px; padding: 12px 16px; align-content: start;
}
.pk-cell {
  position: relative; height: 150px; border-radius: 12px; overflow: hidden;
  cursor: pointer; border: 2px solid transparent; background: var(--card-2);
  transition: .12s; user-select: none;
}
.pk-cell img { width: 100%; height: 100%; object-fit: cover; display: block; pointer-events: none; }
.pk-cell:hover { transform: translateY(-2px); box-shadow: 0 8px 20px rgba(0,0,0,.4); }
.pk-cell.on {
  border-color: var(--pur);
  box-shadow: 0 0 0 2px rgba(138,92,255,.35), 0 8px 20px rgba(138,92,255,.25);
}
.pk-cell.on::after { content: ''; position: absolute; inset: 0; background: rgba(138,92,255,.16); }
.pk-check {
  position: absolute; top: 6px; right: 6px; width: 22px; height: 22px; border-radius: 50%;
  display: grid; place-items: center; font-size: 12px; font-weight: 800; z-index: 2;
  background: rgba(0,0,0,.45); color: transparent; border: 1.5px solid rgba(255,255,255,.7);
}
.pk-cell.on .pk-check {
  background: var(--grad); border-color: transparent; color: #fff;
  box-shadow: 0 0 10px rgba(138,92,255,.6);
}
.pk-cell-kind {
  position: absolute; left: 6px; top: 6px; font-size: 10px; padding: 2px 7px;
  border-radius: 999px; background: rgba(0,0,0,.55); color: #dcd6ff; z-index: 2;
}
.pk-cell-meta {
  position: absolute; left: 0; right: 0; bottom: 0; padding: 14px 8px 5px;
  font-size: 10.5px; color: #e8e8f2; z-index: 2; font-variant-numeric: tabular-nums;
  background: linear-gradient(transparent, rgba(0,0,0,.75));
}
.pk-empty { grid-column: 1 / -1; }
.pk-foot {
  position: relative; display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  padding: 10px 16px; border-top: 1px solid var(--line); min-height: 54px; flex-shrink: 0;
  background: linear-gradient(180deg, transparent, rgba(138,92,255,.05));
}
.pk-count { font-size: 12px; color: var(--sub); }
.pk-more { width: auto; display: inline-block; margin: 0; padding: 6px 14px; }
.pk-err { font-size: 12px; color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.pk-bar {
  margin-left: auto; display: flex; align-items: center; gap: 10px;
  font-size: 13px; color: var(--txt);
  opacity: 0; transform: translateY(6px); transition: .18s; pointer-events: none;
}
.pk-bar.show { opacity: 1; transform: none; pointer-events: auto; }
.pk-bar b { color: var(--pur); font-size: 16px; font-variant-numeric: tabular-nums; }
/* ---- 计划管理（2026-09-12 新增）---- */
.tc-plan-save { margin-left: 8px; }
.tc-plans { display: flex; flex-direction: column; gap: 14px; }
.tc-plan-sec { background: color-mix(in srgb, var(--card) 55%, transparent); border: 1px solid var(--line); border-radius: 14px; padding: 11px; }
.tc-plan-sec-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 9px; }
.tc-plan-sec-head > span:first-child { font-size: 13px; font-weight: 700; color: var(--txt); }
.tc-plan-sec-sub { font-size: 11px; color: var(--sub); }

/* ---- 计划管理：统一卡片（2026-09-21 重构 · 草稿 + 5 状态页签共用一套模板/交互）---- */
.tc-plan-card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; margin-bottom: 8px; overflow: hidden; transition: border-color .15s, box-shadow .15s; }
.tc-plan-card:last-child { margin-bottom: 0; }
.tc-plan-card.on { border-color: rgba(138,92,255,.5); box-shadow: 0 0 0 1px rgba(138,92,255,.12), 0 4px 16px rgba(138,92,255,.12); }
.tc-plan-card.ok { border-left: 2px solid rgba(61,220,132,.5); }
.tc-plan-card.bad { border-left: 2px solid rgba(255,77,141,.45); }
.tc-plan-card.run { border-left: 2px solid rgba(138,92,255,.5); }
.tc-plan-card.warn { border-left: 2px solid rgba(240,160,32,.5); }
.tc-plan-card.off { border-left: 2px solid var(--line); }
.tc-pc-head { display: flex; align-items: center; gap: 9px; padding: 10px 11px; cursor: pointer; flex-wrap: wrap; }
.tc-pc-head:hover { background: color-mix(in srgb, var(--txt) 6%, transparent); }
.tc-pc-arrow { font-size: 10px; color: var(--sub); transition: transform .2s; flex-shrink: 0; }
.tc-pc-arrow.open { transform: rotate(90deg); }
.tc-pc-name { font-size: 13px; font-weight: 600; color: var(--txt); flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tc-pc-chan { font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--line); color: var(--sub); flex-shrink: 0; }
.tc-pc-chan.on { color: color-mix(in srgb, var(--blue) 72%, var(--txt)); border-color: rgba(80,180,255,.45); background: rgba(80,180,255,.1); }
.tc-pc-count { font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; white-space: nowrap; flex-shrink: 0; }
.tc-pc-prog { font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; white-space: nowrap; flex-shrink: 0; display: inline-flex; align-items: center; gap: 6px; }
.tc-pc-failed { color: color-mix(in srgb, var(--pink) 85%, var(--txt)); font-weight: 600; }
.tc-pc-bar { position: relative; flex: 1 1 100%; height: 6px; border-radius: 999px; background: rgba(138,92,255,.12); overflow: hidden; margin-top: 2px; }
.tc-pc-bar-fill { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--green), #7ee0a8); box-shadow: 0 0 8px rgba(61,220,132,.4); transition: width .4s ease; }
.tc-pc-state { font-size: 11px; padding: 2px 9px; border-radius: 999px; border: 1px solid var(--line); color: var(--sub); white-space: nowrap; flex-shrink: 0; background: color-mix(in srgb, var(--txt) 4%, transparent); }
.tc-pc-state.run { color: color-mix(in srgb, var(--pur) 72%, var(--txt)); border-color: rgba(138,92,255,.5); background: rgba(138,92,255,.14); box-shadow: 0 0 10px rgba(138,92,255,.12); }
.tc-pc-state.ok { color: var(--green); border-color: rgba(61,220,132,.45); background: rgba(61,220,132,.1); }
.tc-pc-state.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); border-color: rgba(255,77,141,.45); background: rgba(255,77,141,.1); }
.tc-pc-state.off { color: var(--sub); border-color: var(--line); background: rgba(139,147,167,.08); }
.tc-pc-state.warn { color: color-mix(in srgb, var(--warn) 80%, var(--txt)); border-color: rgba(240,160,32,.45); background: rgba(240,160,32,.1); }
.tc-pc-meta { padding: 0 11px 6px; font-size: 11px; color: var(--sub); }
.tc-pc-dates { display: flex; flex-wrap: wrap; gap: 3px 12px; padding: 0 11px 8px; font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; }
.tc-pc-dates i { font-style: normal; opacity: .6; margin-right: 4px; }
.tc-pc-tail { opacity: .85; }
.tc-pc-ops { display: flex; gap: 6px; padding: 0 11px 10px; flex-wrap: wrap; }
.tc-pc-detail { margin-top: 2px; padding: 10px; background: color-mix(in srgb, var(--txt) 3%, transparent); border-top: 1px solid var(--line); }
.tc-pc-detail-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 600; color: var(--txt); margin-bottom: 8px; }
.tc-pc-detail-loading { font-size: 12px; color: var(--sub); padding: 6px 0; }
.tc-pc-detail-loading.bad { color: var(--bad, #ff6b6b); }
.tc-pc-detail-list { display: flex; flex-direction: column; gap: 5px; max-height: 360px; overflow-y: auto; }
.tc-pc-line { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; padding: 6px 8px; border-radius: 9px; background: color-mix(in srgb, var(--card-2) 60%, transparent); cursor: pointer; }
.tc-pc-line.ok { border-left: 2px solid var(--green); }
.tc-pc-line.bad { border-left: 2px solid #ff6b9d; }
.tc-pc-line.run { border-left: 2px solid var(--pur); }
/* 选中明细行高亮：紫色调底色 + 内描边，深浅色主题都用 --pur 混合自动适配 */
.tc-pc-line.sel { background: color-mix(in srgb, var(--pur) 12%, transparent); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--pur) 45%, transparent); }
.tc-pc-idx { flex: 0 0 20px; height: 20px; border-radius: 6px; font-size: 11px; font-weight: 700; display: grid; place-items: center; background: rgba(138,92,255,.15); color: color-mix(in srgb, var(--pur) 72%, var(--txt)); }
.tc-pc-prompt { flex: 1 1 auto; min-width: 0; color: var(--txt); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tc-pc-size { flex: 0 0 auto; font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; }
.tc-pc-st { flex: 0 0 auto; font-size: 11px; color: var(--sub); white-space: nowrap; }
.tc-pc-st.ok { color: var(--green); }
.tc-pc-st.bad { color: color-mix(in srgb, var(--pink) 82%, var(--txt)); }
.tc-pc-st.run { color: color-mix(in srgb, var(--pur) 72%, var(--txt)); }
.tc-pc-time { flex: 0 0 auto; font-size: 11px; color: var(--sub); font-variant-numeric: tabular-nums; white-space: nowrap; }
.tc-pc-imgs { display: flex; gap: 4px; flex: 0 0 auto; }
.tc-pc-imgs img { width: 30px; height: 30px; object-fit: cover; border-radius: 6px; cursor: zoom-in; border: 1px solid var(--line); }
.tc-pc-noimg { flex: 0 0 auto; color: var(--sub); opacity: .5; }
.tc-pc-ops { display: flex; gap: 4px; flex: 0 0 auto; }

.tc-sched-mask {
  position: fixed; inset: 0; z-index: 3300; background: rgba(0,0,0,.72);
  display: grid; place-items: center; outline: none;
}
.tc-sched-dialog {
  width: min(500px, 94vw); background: var(--panel); border: 1px solid var(--line);
  border-radius: 16px; box-shadow: 0 24px 70px rgba(0,0,0,.5); overflow: hidden;
}
.tc-sched-head {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  padding: 14px 16px; border-bottom: 1px solid var(--line);
}
.tc-sched-title { font-size: 14px; font-weight: 700; color: var(--txt); }
.tc-sched-sub { font-size: 11px; color: var(--sub); margin-top: 3px; }
.tc-sched-close {
  width: 28px; height: 28px; padding: 0;
  color: var(--sub); font-size: 15px;
}
.tc-sched-close:hover { color: var(--txt); background: color-mix(in srgb, var(--txt) 8%, transparent); }
.tc-sched-body { padding: 14px 16px; display: flex; flex-direction: column; gap: 11px; }
.tc-sched-info { display: flex; gap: 7px; flex-wrap: wrap; }
.tc-si-chip {
  font-size: 11.5px; padding: 5px 10px; border-radius: 8px;
  background: color-mix(in srgb, var(--pur) 10%, var(--card-2));
  border: 1px solid color-mix(in srgb, var(--pur) 28%, var(--line));
  color: color-mix(in srgb, var(--pur) 65%, var(--txt));
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.tc-sched-row { display: flex; align-items: center; gap: 10px; }
.tc-sched-lab { font-size: 12px; color: var(--sub); width: 66px; flex-shrink: 0; }
.tc-sched-quick { display: flex; gap: 6px; flex-wrap: wrap; }
.tc-sched-quick .qq-btn { min-height: 34px; }

/* ---- Element Plus 下拉 / 日期控件适配（2026-09-13）----
   触发器统一走项目 token（--panel/--line），与原生 .qq-input 视觉同高同圆角；
   浮层通过 popper-class 指定全局类名，在下方的全局样式块中覆盖暗色主题。 */
:deep(.qq-select) { width: 100%; }
:deep(.qq-select .el-select__wrapper),
:deep(.tc-el-pick .el-input__wrapper) {
  min-height: 34px; background: var(--panel); border: 1px solid var(--line);
  border-radius: 10px; box-shadow: none;
}
:deep(.qq-select .el-select__wrapper:hover),
:deep(.tc-el-pick .el-input__wrapper:hover) { border-color: var(--pur); }
:deep(.qq-select .el-select__wrapper.is-focused),
:deep(.qq-select .el-select__wrapper.is-hovering),
:deep(.tc-el-pick .el-input__wrapper.is-focus) {
  border-color: var(--pur); box-shadow: 0 0 0 2px rgba(138,92,255,.2);
}
:deep(.qq-select .el-select__placeholder),
:deep(.qq-select .el-select__selected-item) { font-size: 13px; }
:deep(.qq-select .el-select__placeholder.is-transparent) { color: var(--sub); }
:deep(.qq-select .el-select__caret) { color: var(--sub); }
:deep(.tc-el-pick .el-input__inner) { font-size: 13px; color: var(--txt); }
:deep(.tc-el-pick .el-input__prefix),
:deep(.tc-el-pick .el-input__suffix) { color: var(--sub); }
/* 计划 / 下发任务表单：下拉撑满字段宽度（.tc-field 是 112px 定宽列） */
.tc-up-scale :deep(.el-select),
.tc-form-row :deep(.el-select) { width: 100%; }
/* 定时弹窗：占满标签右侧剩余宽度 */
.tc-sched-row :deep(.el-select),
.tc-sched-row :deep(.el-date-editor) { flex: 1; min-width: 0; width: auto; }
/* 图片选择器筛选区：紧凑 32px，宽度与原控件一致 */
.pk-sel { width: 132px; }
.pk-filters :deep(.el-select) { padding: 0; }
.pk-filters :deep(.el-select .el-select__wrapper),
.pk-filters :deep(.el-date-editor .el-input__wrapper) { min-height: 32px; border-radius: 9px; }
.pk-filters :deep(.el-date-editor) { flex: 0 0 140px; }
.tc-sched-hint { font-size: 11px; color: var(--sub); line-height: 1.6; }
.tc-sched-err { font-size: 12px; color: color-mix(in srgb, var(--pink) 88%, var(--txt)); }
.tc-sched-foot {
  display: flex; align-items: center; gap: 8px; padding: 12px 16px;
  border-top: 1px solid var(--line);
}
.tc-sched-foot .qq-btn { min-height: 34px; }
.tc-sched-sp { flex: 1; }

.qq-btn.warn { color: color-mix(in srgb, var(--warn) 80%, var(--txt)); border-color: rgba(240,160,32,.4); background: rgba(240,160,32,.08); }
.qq-btn.warn:hover { background: rgba(240,160,32,.18); }
::deep(.qq-select .el-select__selected-item) { color: var(--txt); }
::deep(.tc-el-pick .el-input__icon) { color: var(--sub); }
::deep(.qq-select .el-select__wrapper.is-disabled) { opacity: .55; cursor: not-allowed; }
.tc-badge { display: inline-block; margin-left: 6px; padding: 0 7px; border-radius: 999px; font-size: 11px; font-weight: 700; color: color-mix(in srgb, var(--pur) 72%, var(--txt)); background: rgba(138,92,255,.16); font-variant-numeric: tabular-nums; }
</style>

<style>
/* ---- 任务中心 Element Plus 浮层主题（2026-09-13，兼容浅色/暗色）----
   popper 会被 teleport 到 body，scoped :deep() 无法命中，
   因此用任务中心专用的全局类名覆盖。颜色全部走 CSS 变量，
   由 html.light / html.dark 切换，深浅主题自动适配。 */
.el-popper.qq-select-dropdown,
.el-popper.tc-el-picker-popper,
.el-popper.tc-el-picker-popper .el-picker-panel {
  background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
  box-shadow: 0 10px 30px rgba(0,0,0,.28); color: var(--txt);
}
.qq-select-dropdown .el-select-dropdown__item { color: var(--txt); }
.qq-select-dropdown .el-select-dropdown__item.hover,
.qq-select-dropdown .el-select-dropdown__item:hover { color: var(--txt); background: rgba(138,92,255,.12); }
.qq-select-dropdown .el-select-dropdown__item.selected {
  color: var(--pur); font-weight: 600; background: color-mix(in srgb, var(--pur) 12%, transparent);
}

.tc-el-picker-popper .el-picker-panel { color: var(--txt); background: transparent; box-shadow: none; border: 0; }
.tc-el-picker-popper .el-date-picker__header,
.tc-el-picker-popper .el-picker-panel__content,
.tc-el-picker-popper .el-date-table th { color: var(--txt); }
.tc-el-picker-popper .el-date-table td.available:hover { color: var(--pur); }
.tc-el-picker-popper .el-date-table td.current:not(.disabled) span,
.tc-el-picker-popper .el-date-table td.today span { background: var(--pur); color: #fff; font-weight: 600; }
.tc-el-picker-popper .el-time-spinner__item.active:not(.disabled) { color: var(--pur); font-weight: 700; }
.tc-el-picker-popper .el-time-spinner__item:hover:not(.disabled):not(.active) { color: var(--pur); }
.tc-el-picker-popper .el-button.is-text { color: var(--sub); }
.tc-el-picker-popper .el-button.is-text:hover { color: var(--pur); }
.tc-el-picker-popper .el-picker-panel__icon-btn { color: var(--sub); }
.tc-el-picker-popper .el-picker-panel__icon-btn:hover { color: var(--pur); }
</style>
