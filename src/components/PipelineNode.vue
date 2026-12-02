<template>
  <div
    class="pipeline-node-vf"
    :class="[`status-${status.key}`, { selected: selected }]"
    :style="nodeStyle"
  >
    <div class="node-border" :style="{ background: `linear-gradient(135deg, ${meta.color} 0%, transparent 40%, transparent 60%, ${meta.color} 100%)` }" />
    <Handle type="target" :position="handlePosition.target" class="vf-handle target" :style="{ background: meta.color, boxShadow: `0 0 8px ${meta.color}` }" :is-connectable="false" />
    <div class="node-header" :style="{ background: `linear-gradient(90deg, ${meta.color}2e 0%, transparent 100%)` }">
      <div class="node-icon" :style="{ background: `linear-gradient(135deg, ${meta.color} 0%, ${meta.accent} 100%)`, color: '#0a0f1f' }">{{ meta.icon }}</div>
      <div class="node-titles">
        <div class="node-title">{{ meta.title }}</div>
        <div class="node-subtitle">{{ meta.subtitle }}</div>
      </div>
      <div :class="['node-status', `dot-${status.key}`]">
        <span class="dot" />
        <span class="text">{{ status.text }}</span>
      </div>
    </div>
    <div class="node-body">
      <div v-if="loading" class="loading-skel">
        <div class="skel-line" />
        <div class="skel-line short" />
        <div class="skel-line" />
      </div>
      <template v-else>
        <!-- info -->
        <template v-if="stage === 'info'">
          <div class="data-row"><span class="lbl">项目名</span><b class="val">{{ payload.name || '—' }}</b></div>
          <div class="data-row"><span class="lbl">剧本版本</span><b class="val mono">v{{ payload.story_version }}</b></div>
          <div class="data-row"><span class="lbl">创建</span><b class="val small">{{ fmtTime(payload.created_at) }}</b></div>
          <div class="data-row"><span class="lbl">更新</span><b class="val small">{{ fmtTime(payload.updated_at) }}</b></div>
        </template>
        <!-- novel -->
        <template v-else-if="stage === 'novel'">
          <div class="data-row"><span class="lbl">字数</span><b class="val big">{{ payload.char_count }}</b></div>
          <div class="data-row"><span class="lbl">版本</span><b class="val mono">v{{ payload.version }}</b></div>
          <div class="data-row"><span class="lbl">状态</span><b :class="['val', payload.has_text ? 'ok' : 'pending']">{{ payload.has_text ? '✓ 已输入' : '○ 待输入' }}</b></div>
          <div class="text-preview"><span class="quote">"</span>{{ previewText }}<span class="quote">"</span></div>
        </template>
        <!-- script -->
        <template v-else-if="stage === 'script'">
          <div class="kv-3col">
            <div class="kvc"><b class="kvc-val">{{ payload.characters_count }}</b><span class="kvc-lbl">角色</span></div>
            <div class="kvc"><b class="kvc-val">{{ payload.scenes_in_setting_count }}</b><span class="kvc-lbl">场景</span></div>
            <div class="kvc"><b class="kvc-val">{{ payload.scenes_count }}</b><span class="kvc-lbl">分场</span></div>
          </div>
          <div class="data-row"><span class="lbl">主题</span><b class="val">{{ payload.theme || '—' }}</b></div>
          <div class="data-row"><span class="lbl">风格</span><b class="val">{{ payload.tone || '—' }}</b></div>
        </template>
        <!-- segments（汇总：摘要模式） -->
        <template v-else-if="stage === 'segments'">
          <div class="data-row"><span class="lbl">片段总数</span><b class="val big">{{ payload.segments.length }}</b></div>
          <div class="data-row"><span class="lbl">已生成视频</span><b class="val big ok">{{ payload.stats.segments_with_video }}</b></div>
          <div class="progress-bar">
            <div class="progress-fill" :style="{ width: payload.stats.completion_rate + '%', background: `linear-gradient(90deg, ${meta.color} 0%, ${meta.accent} 100%)` }" />
            <span class="progress-text">{{ payload.stats.completion_rate }}%</span>
          </div>
        </template>
        <!-- videos（汇总：摘要模式） -->
        <template v-else-if="stage === 'videos'">
          <div class="data-row"><span class="lbl">已生成</span><b class="val big">{{ payload.vids.length }} / {{ payload.segments.length }}</b></div>
          <div class="data-row"><span class="lbl">完成度</span><b class="val ok">{{ payload.stats.completion_rate }}%</b></div>
        </template>
        <!-- scenes-group: 8 个分场横向预览 -->
        <template v-else-if="stage === 'scenes-group'">
          <div class="big-num">
            <b class="big-num-val">{{ (payload.scenes || []).length }}</b>
            <span class="big-num-lbl">个分场</span>
          </div>
          <div class="thumb-row">
            <div v-for="i in Math.min(6, (payload.scenes || []).length)" :key="i" class="thumb-cell">{{ i }}</div>
            <div v-if="(payload.scenes || []).length > 6" class="thumb-more">+{{ (payload.scenes || []).length - 6 }}</div>
          </div>
          <div class="data-row"><span class="lbl">角色</span><b class="val">{{ (payload.setting?.characters || []).length }}</b></div>
          <div class="expand-hint">↧ 展开 8 个分场</div>
        </template>
        <template v-else-if="stage === 'segments-group'">
          <div class="big-num">
            <b class="big-num-val">{{ payload.shotTotal || 0 }}</b>
            <span class="big-num-lbl">个分镜（每个分场 {{ payload.avgShotsPerSeg || 0 }} 镜）</span>
          </div>
          <div class="progress-bar">
            <div class="progress-fill" :style="{ width: payload.stats.completion_rate + '%', background: `linear-gradient(90deg, ${meta.color} 0%, ${meta.accent} 100%)` }" />
            <span class="progress-text">视频 {{ payload.stats.completion_rate }}%</span>
          </div>
          <div class="seg-shots-grid">
            <div v-for="s in payload.segments" :key="s.segment_id" class="seg-shots-cell" :class="{ 'has-vid': s.video_url }">
              <b class="seg-num">场{{ s.index }}</b>
              <div class="shot-dots">
                <span v-for="i in (s.shots_count || 0)" :key="i" class="shot-dot" />
              </div>
            </div>
          </div>
        </template>
        <!-- videos-group: 片段视频缩略图网格 -->
        <template v-else-if="stage === 'videos-group'">
          <div class="big-num">
            <b class="big-num-val">{{ payload.vids.length }}</b>
            <span class="big-num-lbl">/ {{ payload.segments.length }} 片段视频</span>
          </div>
          <div class="vid-grid">
            <div v-for="s in payload.vids.slice(0, 4)" :key="s.segment_id" class="vid-cell">
              <img v-if="s.thumbnail_url" :src="s.thumbnail_url" class="vid-thumb" />
              <video v-else-if="s.video_url" :src="s.video_url" muted preload="metadata" class="vid-thumb" />
              <div v-else class="vid-placeholder">场{{ s.index }}</div>
              <div class="vid-cap">场{{ s.index }}（{{ s.shots_count || 0 }}镜）</div>
            </div>
            <div v-if="payload.vids.length > 4" class="vid-more">+{{ payload.vids.length - 4 }}</div>
            <div v-if="!payload.vids.length" class="vid-empty">暂无视频</div>
          </div>
        </template>
        <!-- scene-sub: 分场 sub-node（小卡） -->
        <template v-else-if="stage === 'scene-sub'">
          <div class="data-row"><span class="lbl">分场</span><b class="val mono">#{{ payload.scene.index }}</b></div>
          <div class="data-row" v-if="payload.scene.characters && payload.scene.characters.length"><span class="lbl">角色</span><b class="val small">{{ payload.scene.characters.slice(0, 2).join('、') }}{{ payload.scene.characters.length > 2 ? '…' : '' }}</b></div>
          <div class="text-preview" style="font-size:10px; padding:5px 7px; margin-top:0"><span class="quote">"</span>{{ (payload.scene.summary || '（无简介）').slice(0, 50) }}{{ (payload.scene.summary || '').length > 50 ? '…' : '' }}<span class="quote">"</span></div>
        </template>
        <!-- shot-sub: 分镜 sub-node（小绿点卡） -->
        <template v-else-if="stage === 'shot-sub'">
          <div class="data-row"><span class="lbl">分镜</span><b class="val mono">#{{ payload.shotIdx }} / {{ payload.totalShots }}</b></div>
          <div class="data-row"><span class="lbl">所属分场</span><b class="val mono">场 {{ payload.segment.index }}</b></div>
          <div class="data-row"><span class="lbl">分镜视频</span>
            <b :class="['val', payload.segment.video_url ? 'ok' : 'pending']">{{ payload.segment.video_url ? '✓ 已合成' : '○ 待生成' }}</b>
          </div>
        </template>
        <!-- video-sub: 视频 sub-node（缩略图卡） -->
        <template v-else-if="stage === 'video-sub'">
          <div class="vid-mini">
            <img v-if="payload.segment.thumbnail_url" :src="payload.segment.thumbnail_url" class="vid-mini-thumb" />
            <video v-else-if="payload.segment.video_url" :src="payload.segment.video_url" muted preload="metadata" class="vid-mini-thumb" />
            <div v-else class="vid-mini-placeholder">▶</div>
          </div>
          <div class="data-row"><span class="lbl">分场</span><b class="val mono">场{{ payload.segment.index }} · {{ payload.segment.shots_count || 0 }} 镜</b></div>
        </template>
        <!-- synth -->
        <template v-else-if="stage === 'synth'">
          <div class="data-row">
            <span class="lbl">状态</span>
            <b :class="['val', synthStatusClass]">{{ synthStatusText }}</b>
          </div>
          <div class="data-row"><span class="lbl">任务</span><b class="val mono small">{{ (payload.task_id || '—').slice(0, 14) }}</b></div>
          <div class="data-row"><span class="lbl">完成</span><b class="val small">{{ fmtTime(payload.finished_at) }}</b></div>
        </template>
        <!-- output -->
        <template v-else-if="stage === 'output'">
          <div v-if="!payload.result_url" class="empty-state">
            <div class="empty-icon">📦</div>
            <div>尚未合成完整成片</div>
          </div>
          <div v-else>
            <div class="output-preview">
              <div class="output-icon">▶</div>
              <div class="output-text">完整成片已合成</div>
            </div>
            <a v-if="payload.result_url" :href="payload.result_url" target="_blank" download class="pill-btn primary" style="text-decoration:none;display:flex">
              <span style="margin-right:4px">⬇</span>下载完整成片
            </a>
          </div>
        </template>
      </template>
    </div>
    <Handle type="source" :position="handlePosition.source" class="vf-handle source" :style="{ background: meta.color, boxShadow: `0 0 8px ${meta.color}` }" :is-connectable="false" />
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'

const props = defineProps({
  data: { type: Object, required: true },
  selected: { type: Boolean, default: false },
})

const stage = computed(() => props.data.stage)
const meta = computed(() => props.data.meta)
const status = computed(() => props.data.status || { key: 'empty', text: '—' })
const payload = computed(() => props.data.payload || {})
const loading = computed(() => !props.data.payload || Object.keys(props.data.payload).length === 0)

// 不同 stage 用不同 handle 位置（sub-nodes 用上下）
const handlePosition = computed(() => {
  const s = stage.value
  if (s === 'scene-sub')  return { target: Position.Top,    source: Position.Bottom }
  if (s === 'shot-sub')   return { target: Position.Top,    source: Position.Bottom }
  if (s === 'video-sub')  return { target: Position.Top,    source: Position.Top    } // 顶部收分镜线 + 顶部发到 group（2 个 handle）
  return { target: Position.Left, source: Position.Right }
})

const previewText = computed(() => {
  const t = payload.value.text
  if (!t) return '（暂无小说文本）'
  return t.length > 60 ? t.slice(0, 60) + '…' : t
})

const synthStatusText = computed(() => {
  const s = payload.value.status
  if (s === 'succeeded') return '✓ 已合成'
  if (s === 'failed') return '✗ 失败'
  return s || '○ 未开始'
})
const synthStatusClass = computed(() => {
  const s = payload.value.status
  if (s === 'succeeded') return 'ok'
  if (s === 'failed') return 'fail'
  return 'pending'
})

const nodeStyle = computed(() => ({
  '--node-color': meta.value.color,
  '--node-accent': meta.value.accent,
  '--node-width': props.data.width ? `${props.data.width}px` : '240px',
  background: status.value.key === 'empty'
    ? 'linear-gradient(180deg, rgba(30, 41, 59, 0.65) 0%, rgba(15, 23, 42, 0.78) 100%)'
    : 'linear-gradient(180deg, rgba(30, 41, 59, 0.92) 0%, rgba(15, 23, 42, 0.97) 100%)',
  border: `1px solid ${status.value.key === 'empty' ? 'rgba(148, 163, 184, 0.15)' : meta.value.color + '40'}`,
}))

function fmtTime(ts) {
  if (!ts) return '—'
  if (typeof ts === 'string' && ts.length > 10) return ts
  if (typeof ts === 'number') {
    const v = ts > 1e12 ? ts : ts * 1000
    const dt = new Date(v)
    if (isNaN(dt.getTime())) return String(ts)
    return dt.toLocaleString('zh-CN')
  }
  return String(ts)
}
</script>

<style scoped>
.pipeline-node-vf {
  position: relative;
  border-radius: 14px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.55), 0 4px 12px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  cursor: move;
  width: var(--node-width, 240px);
  min-width: var(--node-width, 240px);
  max-width: var(--node-width, 240px);
  overflow: hidden;
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}
.pipeline-node-vf.selected {
  transform: translateY(-2px);
  box-shadow: 0 20px 48px rgba(0, 0, 0, 0.65), 0 8px 20px rgba(0, 0, 0, 0.4), 0 0 0 1.5px var(--node-color), 0 0 36px var(--node-color);
  z-index: 10;
}
.pipeline-node-vf .node-border {
  position: absolute; inset: 0; border-radius: 14px; padding: 1.5px;
  -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
  -webkit-mask-composite: xor; mask-composite: exclude;
  pointer-events: none; opacity: 0.9;
}
.node-header {
  display: flex; align-items: center; gap: 10px;
  padding: 11px 13px;
  border-bottom: 1px solid rgba(148, 163, 184, 0.1);
  border-radius: 13px 13px 0 0;
  position: relative;
  z-index: 1;
}
.node-icon {
  width: 36px; height: 36px; display: flex; align-items: center; justify-content: center;
  border-radius: 10px; font-size: 18px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.18);
  flex: 0 0 auto;
  font-weight: 700;
}
.node-titles { flex: 1; min-width: 0; }
.node-title { font-size: 13.5px; font-weight: 700; color: #f8fafc; letter-spacing: 0.2px; line-height: 1.2; }
.node-subtitle { font-size: 10px; color: #94a3b8; font-weight: 500; text-transform: uppercase; letter-spacing: 0.6px; margin-top: 2px; }
.node-status {
  display: flex; align-items: center; gap: 4px;
  padding: 3px 8px;
  background: rgba(148, 163, 184, 0.1);
  border: 1px solid rgba(148, 163, 184, 0.18);
  border-radius: 999px;
  font-size: 10px; font-weight: 600; color: #cbd5e1;
  flex: 0 0 auto;
  white-space: nowrap;
}
.node-status .dot { width: 6px; height: 6px; border-radius: 50%; background: #94a3b8; }
.node-status.dot-success { background: rgba(74, 222, 128, 0.14); border-color: rgba(74, 222, 128, 0.45); color: #4ade80; }
.node-status.dot-success .dot { background: #4ade80; box-shadow: 0 0 6px #4ade80; }
.node-status.dot-partial { background: rgba(250, 204, 21, 0.14); border-color: rgba(250, 204, 21, 0.45); color: #facc15; }
.node-status.dot-partial .dot { background: #facc15; box-shadow: 0 0 6px #facc15; animation: pulse 1.4s ease-in-out infinite; }
.node-status.dot-failed { background: rgba(248, 113, 113, 0.14); border-color: rgba(248, 113, 113, 0.45); color: #f87171; }
.node-status.dot-failed .dot { background: #f87171; box-shadow: 0 0 6px #f87171; }
.node-status.dot-empty { background: rgba(148, 163, 184, 0.1); border-color: rgba(148, 163, 184, 0.18); color: #94a3b8; }
.node-status.dot-empty .dot { background: #64748b; }
.node-body {
  padding: 11px 13px 13px;
  font-size: 11.5px; color: #cbd5e1;
  position: relative; z-index: 1;
  display: flex; flex-direction: column; gap: 6px;
}
.data-row { display: flex; align-items: center; justify-content: space-between; gap: 6px; line-height: 1.4; }
.lbl { color: #94a3b8; font-size: 11px; }
.val { color: #e2e8f0; font-weight: 600; font-size: 11.5px; }
.val.big { font-size: 16px; color: var(--node-color); font-weight: 700; }
.val.ok { color: #4ade80; }
.val.mono { font-family: ui-monospace, 'JetBrains Mono', monospace; }
.val.small { font-size: 10.5px; color: #94a3b8; font-weight: 500; }
.val.pending { color: #facc15; }
.val.fail { color: #f87171; }
.big-num { display: flex; align-items: baseline; gap: 6px; padding: 2px 0; }
.big-num-val { font-size: 26px; color: var(--node-color); font-weight: 800; line-height: 1; letter-spacing: -0.5px; }
.big-num-lbl { font-size: 11px; color: #94a3b8; font-weight: 600; }
.thumb-row { display: flex; gap: 3px; flex-wrap: wrap; padding: 4px 0; }
.thumb-cell {
  width: 22px; height: 22px;
  display: flex; align-items: center; justify-content: center;
  background: rgba(34, 211, 238, 0.18);
  border: 1px solid rgba(34, 211, 238, 0.45);
  border-radius: 5px;
  font-size: 10px; font-weight: 700; color: #22d3ee;
  font-family: ui-monospace, monospace;
  position: relative;
}
.thumb-cell.has-vid { background: rgba(74, 222, 128, 0.18); border-color: rgba(74, 222, 128, 0.5); color: #4ade80; }
.thumb-cell .vid-mark { position: absolute; top: -5px; right: -5px; font-size: 8px; background: #4ade80; color: #0a0f1f; border-radius: 50%; width: 11px; height: 11px; display: flex; align-items: center; justify-content: center; font-weight: 900; }
.thumb-more { padding: 2px 6px; font-size: 10px; font-weight: 700; color: #94a3b8; background: rgba(0,0,0,0.3); border-radius: 5px; }
.vid-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; padding: 4px 0; }
.vid-cell { position: relative; aspect-ratio: 16/9; background: rgba(0,0,0,0.5); border-radius: 5px; overflow: hidden; border: 1px solid rgba(251, 191, 36, 0.4); }
.vid-thumb { width: 100%; height: 100%; object-fit: cover; display: block; }
.vid-placeholder { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; font-size: 13px; color: #fbbf24; font-weight: 800; font-family: ui-monospace, monospace; background: linear-gradient(135deg, rgba(251,191,36,0.15) 0%, rgba(0,0,0,0.3) 100%); }
.vid-cap { position: absolute; bottom: 2px; left: 2px; padding: 1px 5px; background: rgba(0,0,0,0.7); color: #fbbf24; font-size: 9px; font-weight: 700; font-family: ui-monospace, monospace; border-radius: 3px; }
.vid-more { grid-column: 1 / -1; text-align: center; font-size: 10px; font-weight: 700; color: #94a3b8; padding: 2px; }
.vid-empty { grid-column: 1 / -1; text-align: center; font-size: 10px; color: #64748b; padding: 8px; }
.seg-shots-grid { display: grid; grid-template-columns: repeat(8, 1fr); gap: 2px; padding: 4px 0; }
.seg-shots-cell {
  display: flex; flex-direction: column; align-items: center; gap: 2px;
  padding: 3px 1px;
  background: rgba(52, 211, 153, 0.06);
  border: 1px solid rgba(52, 211, 153, 0.2);
  border-radius: 4px;
}
.seg-shots-cell.has-vid { background: rgba(74, 222, 128, 0.15); border-color: rgba(74, 222, 128, 0.5); }
.seg-num { font-size: 8px; color: #94a3b8; font-weight: 700; font-family: ui-monospace, monospace; }
.seg-shots-cell.has-vid .seg-num { color: #4ade80; }
.shot-dots { display: flex; gap: 1px; }
.shot-dot { width: 4px; height: 4px; border-radius: 50%; background: #34d399; display: block; }
.text-preview {
  font-size: 10.5px; color: #cbd5e1; font-style: italic; line-height: 1.5;
  padding: 7px 9px; background: rgba(0, 0, 0, 0.35);
  border-radius: 6px; border-left: 2px solid var(--node-color);
  margin-top: 2px;
}
.text-preview .quote { color: var(--node-color); font-weight: 700; }
.kv-3col { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 4px; margin: 2px 0; }
.kvc {
  display: flex; flex-direction: column; align-items: center; gap: 2px;
  padding: 6px 4px;
  background: rgba(0, 0, 0, 0.3);
  border-radius: 6px;
  border: 1px solid rgba(148, 163, 184, 0.1);
}
.kvc-val { font-size: 15px; color: var(--node-color); font-weight: 700; line-height: 1; }
.kvc-lbl { font-size: 9.5px; color: #94a3b8; font-weight: 500; }
.progress-bar { position: relative; height: 10px; background: rgba(0, 0, 0, 0.4); border-radius: 999px; overflow: hidden; margin: 2px 0; }
.progress-fill { height: 100%; border-radius: 999px; transition: width 0.4s; }
.progress-text { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); font-size: 9.5px; font-weight: 700; color: #fff; text-shadow: 0 1px 2px #000; }
.pill-btn { display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 7px 10px; background: rgba(0, 0, 0, 0.35); border: 1px solid rgba(148, 163, 184, 0.2); border-radius: 6px; color: #e2e8f0; font-size: 11px; font-weight: 600; cursor: pointer; transition: all 0.15s; margin-top: 4px; }
.pill-btn.primary { background: linear-gradient(135deg, var(--node-color) 0%, var(--node-accent) 100%); border-color: var(--node-color); color: #0a0f1f; }
.pill-btn:hover { box-shadow: 0 0 12px var(--node-color); }
.empty-state { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 18px 6px; color: #64748b; font-size: 11px; }
.empty-state .empty-icon { font-size: 24px; opacity: 0.6; }
.output-preview { display: flex; align-items: center; justify-content: center; gap: 10px; height: 60px; background: linear-gradient(135deg, rgba(74, 222, 128, 0.2) 0%, rgba(34, 197, 94, 0.06) 100%); border: 1px solid rgba(74, 222, 128, 0.45); border-radius: 8px; }
.output-icon { width: 32px; height: 32px; display: flex; align-items: center; justify-content: center; background: linear-gradient(135deg, #4ade80 0%, #22c55e 100%); color: #0a0f1f; border-radius: 50%; font-size: 13px; font-weight: 700; }
.output-text { font-size: 12px; color: #4ade80; font-weight: 600; }
.loading-skel { display: flex; flex-direction: column; gap: 6px; padding: 4px 0; }
.skel-line { height: 10px; background: linear-gradient(90deg, rgba(148, 163, 184, 0.1) 0%, rgba(148, 163, 184, 0.2) 50%, rgba(148, 163, 184, 0.1) 100%); background-size: 200% 100%; border-radius: 4px; animation: shimmer 1.4s linear infinite; }
.skel-line.short { width: 60%; }
@keyframes shimmer { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }
@keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
.expand-hint { text-align: center; font-size: 10px; color: var(--node-color); font-weight: 600; padding: 2px 0; border-top: 1px dashed var(--node-color); margin-top: 2px; opacity: 0.85; }
.vid-mini { position: relative; width: 100%; aspect-ratio: 16/9; background: rgba(0,0,0,0.5); border-radius: 6px; overflow: hidden; border: 1px solid rgba(251, 191, 36, 0.4); }
.vid-mini-thumb { width: 100%; height: 100%; object-fit: cover; display: block; }
.vid-mini-placeholder { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center; font-size: 22px; color: #fbbf24; background: linear-gradient(135deg, rgba(251,191,36,0.18) 0%, rgba(0,0,0,0.3) 100%); }
</style>
