// 图生图（i2i）模式定义 —— 单一数据源
//
// 背景：原先这 8 个模式只以字面量数组写在 useI2i.js 内部。文生图页面的「长按拖拽
// 投放层」需要展示同一份模式列表（图标 + 名称 + 说明），若在拖拽层里再写一遍，
// 两边迟早不一致；若让拖拽层直接调 useI2i() 拿 modes，则会在文生图组件树上注册
// 图生图的生命周期钩子（onMounted 拉模板/历史、onDeactivated 停轮询），产生跨模块
// 副作用。故抽成常量模块，两边共用。
//
// icon 采用 emoji：不依赖图标库，零新增依赖，与侧边栏既有 emoji 用法一致。
export const I2I_MODES = [
  { key: 'img2img',    label: '图生图',      tip: '以原图为锚点重新生成，强度越高改动越大',      icon: '🖼️' },
  { key: 'inpaint',    label: '局部重绘',    tip: '涂抹需要修改的区域，仅重绘遮罩部分（denoise 0.6–0.8）', icon: '🖌️' },
  { key: 'outpaint',   label: '扩图',        tip: '向四向扩展画布并由 AI 智能填充新区域',        icon: '↔️' },
  { key: 'upscale',    label: '高清放大',    tip: 'ESRGAN / 4x-UltraSharp 模型超分，可选细节增强', icon: '🔍' },
  { key: 'facefix',    label: '面部修复',    tip: 'GFPGAN / CodeFormer 重建人脸细节',            icon: '😊' },
  { key: 'style',      label: '风格迁移',    tip: '用风格参考图经 IP-Adapter 统一色调/质感',      icon: '🎨' },
  { key: 'controlnet', label: 'ControlNet',  tip: '用原图提取边缘/深度/姿态等结构约束生成',      icon: '🧩' },
  { key: 'reverse',    label: '反推提示词',  tip: '上传参考图，在线视觉+文本模型两阶段反推结构化提示词（可分别选模型）', icon: '🔤' },
]

export default I2I_MODES
