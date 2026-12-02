// ============================================================
// 节点模型（updream 官方取证落地）
// 依据 .tmp/refs/updream_arch_report.txt：
//   node_type 枚举 = file/folder/video/audio/music/image/panorama/text/group/agent_v2
//   内容映射 = video→video_url | audio/music→audio_url | image/panorama→cover_url | text→text_content
//   默认尺寸 = agent_v2→{w:300,h:146} | text→TEXT_NODE_SIZE=280 | DEFAULT_RATIO=[16,9]
//   节点字段 = id/x/y/width/height/name/cover_url/video_url/audio_url/text_content/node_config
// ============================================================

export const NODE_TYPES = [
  'text', 'image', 'video', 'audio', 'music', 'panorama', 'group', 'agent_v2',
]

// 画布新建入口展示的类型（左图标条 + 右键菜单）
export const QUICK_KINDS = [
  { kind: 'text', label: '文本', hint: '富文本节点' },
  { kind: 'image', label: '图片', hint: '图片节点' },
  { kind: 'video', label: '视频', hint: '视频节点' },
  { kind: 'audio', label: '音频', hint: '音频节点' },
  { kind: 'music', label: '音乐', hint: '音乐节点' },
  { kind: 'panorama', label: '全景', hint: '全景图节点' },
  { kind: 'group', label: '分组', hint: '编组节点' },
  { kind: 'agent_v2', label: '智能体', hint: 'AI 智能体节点' },
]

export const NODE_TYPE_LABELS = Object.fromEntries(QUICK_KINDS.map((q) => [q.kind, q.label]))

// ---------- 尺寸常量（updream 源码原值） ----------
export const TEXT_NODE_SIZE = 280          // text 默认 280×280
export const AGENT_V2_SIZE = { w: 300, h: 146 } // agent_v2 默认 300×146
export const NODE_W = 356                  // 通用节点基准宽（文件类）
export const NODE_H = 200                  // 通用节点基准高
export const DEFAULT_RATIO = [16, 9]

export function parseRatio(s) {
  const a = String(s || '').split(':').map(Number)
  return a.length === 2 && a[0] > 0 && a[1] > 0 ? a : DEFAULT_RATIO
}

/** 节点展示尺寸（updream getNodeDisplaySize 等价） */
export function getNodeDisplaySize(n) {
  if (!n) return { w: TEXT_NODE_SIZE, h: TEXT_NODE_SIZE }
  if (n.node_type === 'agent_v2') return { ...AGENT_V2_SIZE }
  if (n.node_type === 'text') {
    const w = n.width && n.width > 0 ? n.width : TEXT_NODE_SIZE
    const h = n.height && n.height > 0 ? n.height : TEXT_NODE_SIZE
    return { w, h }
  }
  const ratio = parseRatio(n.ratio)
  const w = n.width && n.width > 0 ? n.width : 260
  const h = n.height && n.height > 0 ? n.height : Math.max(120, Math.round((w * ratio[1]) / ratio[0]))
  return { w, h }
}

/** 节点内容字段（updream ey() 等价：按 node_type 取内容） */
export function nodeContent(n) {
  if (!n) return ''
  switch (n.node_type) {
    case 'video': return n.video_url || ''
    case 'audio':
    case 'music': return n.audio_url || ''
    case 'image':
    case 'panorama': return n.cover_url || ''
    case 'text': return n.text_content || ''
    default: return n.name || ''
  }
}

/** 新建节点工厂（updream 节点字段模型） */
export function createCanvasNode(kind, opts = {}) {
  const size = kind === 'agent_v2' ? { ...AGENT_V2_SIZE }
    : kind === 'text' ? { w: TEXT_NODE_SIZE, h: TEXT_NODE_SIZE }
      : { w: NODE_W, h: NODE_H }
  return {
    id: opts.id || uid('n'),
    node_type: kind,
    name: opts.name || NODE_TYPE_LABELS[kind] || kind,
    x: typeof opts.x === 'number' ? opts.x : 120,
    y: typeof opts.y === 'number' ? opts.y : 120,
    width: size.w,
    height: size.h,
    ratio: opts.ratio || (kind === 'text' ? null : '16:9'),
    cover_url: opts.cover_url || '',
    video_url: opts.video_url || '',
    audio_url: opts.audio_url || '',
    text_content: opts.text_content || '',
    node_config: opts.node_config || {},
    prompt: opts.prompt || '',
    is_deleted: false,
  }
}

let _seq = 0
export function uid(prefix = 'n') {
  _seq += 1
  return `${prefix}_${Date.now().toString(36)}${_seq.toString(36)}${Math.random().toString(36).slice(2, 6)}`
}
