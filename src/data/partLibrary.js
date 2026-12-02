// 沙雕动画 · 通用部位库（设计文档：角色部位拆分与通用部位库 V0.2）
// 纯手搓 SVG 零模型；坐标系 512x640 舞台；anchor=旋转轴（仅骨骼六件有）；装饰层 FOLLOW 跟随锚点
export const PART_SLOTS = [
  { key: 'leg_r', label: '右腿', anchor: {x: 286, y: 400} },
  { key: 'leg_l', label: '左腿', anchor: {x: 226, y: 400} },
  { key: 'shoes', label: '鞋', anchor: null },
  { key: 'pants', label: '下装', anchor: null },
  { key: 'body', label: '身体', anchor: {x: 256, y: 215} },
  { key: 'arm_r', label: '右臂', anchor: {x: 316, y: 215} },
  { key: 'arm_l', label: '左臂', anchor: {x: 196, y: 215} },
  { key: 'coat', label: '上衣/裙', anchor: null },
  { key: 'head', label: '头部', anchor: {x: 256, y: 160} },
  { key: 'hair', label: '发型', anchor: null },
  { key: 'headwear', label: '头饰', anchor: null },
  { key: 'acc', label: '配饰', anchor: null },
  { key: 'face', label: '面部细节', anchor: null },
]

// 层序（渲染从底到顶）
export const PART_LAYER_ORDER = ['leg_r', 'leg_l', 'shoes', 'pants', 'body', 'arm_r', 'arm_l', 'coat', 'head', 'hair', 'headwear', 'acc', 'face']

// 自由拼装槽位库已按用户指令清空（2026-09-30）：不符合骨骼绑定的人物素材（火柴人/熊孩头/古风/Q版校服等）全部删除，
// 拼装器唯一体系 = 13 骨骨骼绑定（BONE_TREE/BONE_META 下方）；真实头部库 REAL_HEADS 与 Q 版角色库仍保留（素材库可引用）
export const PART_LIBRARY = []

// 真实头部库（2026-09-29 从朱大镖/虾仁/老穆棍原片 756 角色抠图批量标准化 494 张，512x512 透明底）
// 生成式数据（不硬编码 494 行）；接入拼装器「头部」槽位 → 点击真实头部即换（大头 Q 版比例）
const REAL_HEAD_COUNT = 494
export const REAL_HEADS = Array.from({ length: REAL_HEAD_COUNT }, (_, i) => ({
  id: 'rh_' + String(i).padStart(4, '0'),
  slot: 'head',
  name: '真实头' + String(i).padStart(4, '0'),
  file: 'shadiao-assets/heads/head_' + String(i).padStart(4, '0') + '.png',
  anchor: { x: 256, y: 160 },
  real: true,
}))

// 装饰层跟随的骨骼锚点槽位（换装只换皮肤不动锚点）
export const PART_FOLLOW = {'coat': 'body', 'pants': 'body', 'shoes': 'leg_r', 'hair': 'head', 'headwear': 'head', 'acc': 'body', 'face': 'head'}

// ============ 13 骨骨骼绑定（girl_pink_bone_ready 骨骼角色 · 2026-09-30） ============
// 标准四肢骨骼：body(根) → head / 臂 L/R(上臂→下臂→手) / 腿 L/R(大腿→小腿→脚) = 13 骨 + body 根
// 素材：特写图沿描边线切分（袖口=肘/袜口=膝/鞋口=踝），臂段已旋转竖直（近端关节朝上），枢轴=顶部中心
export const BONE_TREE = [
  { id: 'body', parent: null, label: '身体' },
  { id: 'head', parent: 'body', label: '头' },
  { id: 'arm_l_upper', parent: 'body', label: '左上臂' },
  { id: 'arm_l_lower', parent: 'arm_l_upper', label: '左下臂' },
  { id: 'arm_l_hand', parent: 'arm_l_lower', label: '左手' },
  { id: 'arm_r_upper', parent: 'body', label: '右上臂' },
  { id: 'arm_r_lower', parent: 'arm_r_upper', label: '右下臂' },
  { id: 'arm_r_hand', parent: 'arm_r_lower', label: '右手' },
  { id: 'leg_l_upper', parent: 'body', label: '左大腿' },
  { id: 'leg_l_lower', parent: 'leg_l_upper', label: '左小腿' },
  { id: 'leg_l_foot', parent: 'leg_l_lower', label: '左脚' },
  { id: 'leg_r_upper', parent: 'body', label: '右大腿' },
  { id: 'leg_r_lower', parent: 'leg_r_upper', label: '右小腿' },
  { id: 'leg_r_foot', parent: 'leg_r_lower', label: '右脚' },
]
export const BONE_PARTS = BONE_TREE.map((b) => b.id)
// 素材 meta（与 girl_pink_bone_ready/bones_meta.json 一致；枢轴/远端=归一化到素材 bbox）
export const BONE_META = {
  body: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/body.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 0.553 }, scale: 1.0 },
  head: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/head.png', pivot: { x: 0.5, y: 0.5 }, tip: { x: 0.5, y: 0.5 }, scale: 0.60 },
  arm_l_upper: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_l_upper.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.30 },
  arm_l_lower: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_l_lower.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.16 },
  arm_l_hand: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_l_hand.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.22 },
  arm_r_upper: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_r_upper.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.30 },
  arm_r_lower: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_r_lower.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.16 },
  arm_r_hand: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/arm_r_hand.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.22 },
  leg_l_upper: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_l_upper.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.10 },
  leg_l_lower: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_l_lower.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.10 },
  leg_l_foot: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_l_foot.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.16 },
  leg_r_upper: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_r_upper.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.10 },
  leg_r_lower: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_r_lower.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.10 },
  leg_r_foot: { file: '/shadiao-assets/role/parts_qb/girl_pink_bone_ready/leg_r_foot.png', pivot: { x: 0.5, y: 0.0 }, tip: { x: 0.5, y: 1 }, scale: 0.16 },
}
// 父骨多接点（socket）：子骨枢轴对齐父骨上的归一化接点（body: 头→脖子 / 臂→肩 / 腿→髋）
export const BONE_SOCKETS = {
  body: {
    head: { x: 0.5, y: 0.1 },
    arm_l_upper: { x: 0.3, y: 0.18 },
    arm_r_upper: { x: 0.7, y: 0.18 },
    leg_l_upper: { x: 0.36, y: 0.84 },
    leg_r_upper: { x: 0.64, y: 0.84 },
  },
}
// 骨骼渲染坐标（512×640 舞台）：body 根枢轴（躯干中心）
export const BONE_ROOT = { x: 256, y: 292 }

export const CHIBI_ROLES = [
  { key: 'akari', name: '紲星あかり' },
  { key: 'allial', name: 'アリアル' },
  { key: 'c_usagi', name: '中国うさぎ' },
  { key: 'ccd0500', name: 'フィーちゃん' },
  { key: 'chifuyu', name: '花隈千冬' },
  { key: 'himari', name: '冥鳴ひまり' },
  { key: 'itako', name: '東北イタコ' },
  { key: 'karin', name: '夏色花梨' },
  { key: 'kiritan', name: '東北きりたん' },
  { key: 'kotone', name: '紡乃世詞音' },
  { key: 'maki', name: '弦巻マキ' },
  { key: 'metan', name: '四国めたん' },
  { key: 'millial', name: 'ミリアル' },
  { key: 'minato', name: '双葉湊音' },
  { key: 'moca', name: '宮舞モカ' },
  { key: 'rei', name: '足立レイ' },
  { key: 'rikka', name: '小春六花' },
  { key: 'ririse', name: '彩澄りりせ' },
  { key: 'sasara', name: 'さとうささら' },
  { key: 'sayo', name: '小夜/SAYO' },
  { key: 'seika', name: '京町セイカ' },
  { key: 'syuo', name: '彩澄しゅお' },
  { key: 'teto', name: '重音テト' },
  { key: 'tsudumi', name: 'すずきつづみ' },
  { key: 'tsumugi', name: '春日部つむぎ' },
  { key: 'tuina', name: '如月ついな' },
  { key: 'ui', name: '雨衣' },
  { key: 'una', name: '音街ウナ' },
  { key: 'whitecul', name: 'WhiteCUL' },
  { key: 'yukari', name: '結月ゆかり' },
  { key: 'zundamon', name: 'ずんだもん' },
  { key: 'zunko', name: '東北ずん子' },
]


// 女性 Q 版角色库（2026-09-29 从朱大镖/虾仁成片帧抠图标准化，512×640 透明底）
// 每个角色含 1..N 张表情贴片；expKey 默认取第一张
export const CHIBI_FEMALES = [
  {
    id: 'chibi_fujiao', name: '付娇娇·朱大膘', source: '朱大膘修仙篇 58s/71s 帧抠图', tones: '粉紫渐变裙·金发饰·棕盘发',
    expressions: [
      { key: 'wei', label: '委屈难过', file: 'shadiao-assets/chibi_females/chibi_fujiao01.png' },
      { key: 'chou', label: '愁容', file: 'shadiao-assets/chibi_females/chibi_fujiao02.png' },
      { key: 'ditou', label: '低头委屈', file: 'shadiao-assets/chibi_females/chibi_fujiao03.png' },
      { key: 'you', label: '忧伤蓝紫眸', file: 'shadiao-assets/chibi_females/chibi_fujiao04.png' },
    ],
  },
  {
    id: 'chibi_xinniang', name: '新娘·虾仁', source: '虾仁《大明贤婿》大婚封面抠图', tones: '大红婚服·金冠白飘带',
    expressions: [
      { key: 'idle', label: '红妆微笑', file: 'shadiao-assets/chibi_females/chibi_xinniang.png' },
    ],
  },
  {
    id: 'chibi_nvdi', name: '女帝·虾仁', source: '虾仁《活在大明》海报抠图', tones: '黄底蓝边古装·额间花钿',
    expressions: [
      { key: 'idle', label: '端庄', file: 'shadiao-assets/chibi_females/chibi_nvdi.png' },
    ],
  },
  {
    id: 'chibi_qunxiang', name: '群像少女·虾仁', source: '虾仁《大明贤婿》完结封面抠图', tones: '盘发浅色发饰·弯眼笑',
    expressions: [
      { key: 'idle', label: '弯眼微笑', file: 'shadiao-assets/chibi_females/chibi_qunxiang.png' },
    ],
  },
  // 专业 Q 版立绘库（2026-09-30 p-lux.net VOCALOMAKETS PLちびキャラ 系列 PSD 拆层，3000×3000 高清 → 512×640 标准化，免费可商用）
  // 来源: https://p-lux.net/material_pl_chibi.php ｜ 制作者: ぱすてるくま ｜ 遵守官方角色 guideline + 署名
  // ---- p-lux 专业 Q 版角色（32 个 · 生成式 · 高清 3000×3000 PSD 拆层）----
  ...CHIBI_ROLES.map((r) => ({
    id: 'chibi_' + r.key,
    name: r.name,
    source: 'p-lux PLちびキャラ 全分层 PSD',
    tones: '专业Q版·部位级拼装',
    expressions: [
      { key: 'idle', label: '默认微笑', file: 'shadiao-assets/chibi_females/chibi_' + r.key + '.png' },
    ],
  })),
]

// ============ p-lux 专业 Q 版·部位级拼装库（2026-09-30） ============
// 对齐画布层：512×640 透明底，部位已在正确位置 → 前端按 z 序 img 叠放即构图正确
// 每角色 5 主部位（head 头 / backhair 后发 / cloth 服装 / eye 眼睛 / mouth 口型）
// + 眼睛表情 6 种（基本/ツリ目/ジト目/おっとり/驚き/グルグル）+ 口型 8 种（通常/ニヤリ/ワ/□/M/ω開/八重歯/ムスッ）
const _C = 'shadiao-assets/chibi_parts/'
export const CHIBI_PARTS = CHIBI_ROLES.flatMap((r) =>
  ['head', 'backhair', 'cloth'].map((part, i) => ({
    id: `cp_${r.key}_${part}`,
    role: r.key,
    part,
    roleName: r.name,
    name: `${r.name}·${({ head: '头部', backhair: '后发', cloth: '服装' })[part]}`,
    file: `${_C}${r.key}_${part}.png`,
  }))
)
export const CHIBI_EYES = CHIBI_ROLES.flatMap((r) => {
  const labels = ['基本', 'ツリ目', 'ジト目', 'おっとり', '驚き', 'グルグル']
  return labels.map((lab, i) => ({
    id: `ce_${r.key}_${i}`,
    role: r.key,
    roleName: r.name,
    name: `${r.name}·${lab}眼`,
    file: `${_C}${r.key}_eye_${i}.png`,
  }))
})
export const CHIBI_MOUTHS = CHIBI_ROLES.flatMap((r) => {
  const labels = ['通常', 'ニヤリ', 'ワ', '□', 'M', 'ω開', '八重歯', 'ムスッ']
  return labels.map((lab, i) => ({
    id: `cm_${r.key}_${i}`,
    role: r.key,
    roleName: r.name,
    name: `${r.name}·${lab}`,
    file: `${_C}${r.key}_mouth_${i}.png`,
  }))
})
// 说话口型（リップシンク 6 帧：ん/お/え/う/い/あ）——说话动画专用
export const CHIBI_VOICES = CHIBI_ROLES.flatMap((r) => {
  const labels = ['ん', 'お', 'え', 'う', 'い', 'あ']
  return labels.map((lab, i) => ({
    id: `cv_${r.key}_${i}`,
    role: r.key,
    roleName: r.name,
    name: `${r.name}·${lab}`,
    file: `${_C}${r.key}_voice_${i}.png`,
  }))
})
