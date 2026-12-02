// 沙雕动画模块 · 制作向导 8 步 + 动效六路线（设计文档 §3.4 / §8）
// 全部为纯手搓（无模型）指引；命令模板变量用 {占位} 标注，复制后替换。

export const SHADIAO_PIPELINE_STEPS = [
  {
    step: 1, title: '文案/剧本', icon: '✍️', goal: '写出单集 1-3 分钟的分镜脚本：密集反转 + 结尾钩子。',
    tools: ['Excel / WPS 分镜表', '或直接使用「分镜编排」Tab 的表格'],
    actions: ['写镜号/景别/画面/台词/音效/BGM/时长', '保持每行台词 ≤30 字（TTS 更自然）', '结尾留钩子（下集预告/悬念问题）'],
    commands: [], done: false,
  },
  {
    step: 2, title: '配音', icon: '🎙️', goal: '为每句台词生成配音（真人录音或 TTS）。',
    tools: ['edge-tts（免费，命令模板见右）', 'Azure F0 语音（50万字/月免费，商用需付费版）', 'Audacity（真人录音/剪辑）'],
    actions: ['按分镜表逐句生成，语速 1.0x 起步', '标注每句时长，回填分镜表', '变声可二次处理（Audacity 变速/变调）'],
    commands: [
      { label: 'edge-tts 单句', cmd: 'edge-tts --voice zh-CN-YunxiNeural --text "不是吧，这也能算作业？" --write-media out/line_01.mp3' },
      { label: 'edge-tts 批量（读 lines.txt 每行一句）', cmd: 'while IFS= read -r t; do i=$((i+1)); edge-tts --voice {voice} --text "$t" --write-media out/line_$(printf "%02d" $i).mp3; done < lines.txt' },
      { label: 'FFmpeg 变声（女→男粗）', cmd: 'ffmpeg -i in.mp3 -af "asetrate=44100*0.85,aresample=44100,atempo=1.15" out.mp3' },
    ], done: false,
  },
  {
    step: 3, title: '素材拼装', icon: '🧩', goal: '把素材库的部件拼成人物/场景（分层部件工程，设计文档 §8.1）。',
    tools: ['GIMP（.xcf 分层）', 'Krita（.kra 分层）', 'Inkscape / Figma'],
    actions: ['人物 = 底盘 + head/臂/腿 6 部件，透明 PNG + 锚点对齐', '场景 = 背景/中景/前景分层导出', '统一画幅、光源方向、描边风格（换装才不违和）'],
    commands: [], done: false,
  },
  {
    step: 4, title: '动画动效', icon: '🎬', goal: '让人物/场景动起来（三手法 + 镜头景别映射，设计文档 §8.3/§8.6）。',
    tools: ['剪映（部件关键帧，V0.1 主力）', 'AE + Duik / 龙骨 DragonBones（骨骼）', 'Krita（逐帧）', 'FFmpeg（批处理/转码）'],
    actions: ['手法A：对部件层打位置/缩放/旋转关键帧（挥手=臂层 0°→30°→-30° 循环）', '手法B：绑骨→摆姿势→自动补间', '手法C：逐帧绘制短镜头', '镜头：缩放关键帧 Ken Burns（推近 100%→140%）'],
    commands: [], done: false,
  },
  {
    step: 5, title: '字幕', icon: '💬', goal: '生成与配音对齐的字幕（或花字效果）。',
    tools: ['剪映识别字幕', 'Aegisub（精细校对）', 'CSV → .srt 自动生成（模板见右）'],
    actions: ['台词入点对齐配音', '重点词可用花字放大/变色'],
    commands: [
      { label: 'CSV→SRT 思路（node/脚本）', cmd: '逐行输出：序号 + 入点-->出点 + 台词（入出点由 TTS 时长表驱动）' },
    ], done: false,
  },
  {
    step: 6, title: '合成', icon: '🎚️', goal: '多轨合成：配音 + 音效 + BGM（BGM 压到人声下）。',
    tools: ['剪映多轨', 'Audacity', 'FFmpeg amix'],
    actions: ['BGM 音量压到人声 -18dB 左右（ducking）', '音效按分镜表入点摆放', '检查爆音与音量一致性'],
    commands: [
      { label: 'FFmpeg 混音（人声+音效+BGM 三轨）', cmd: 'ffmpeg -i voice.mp3 -i sfx.wav -i bgm.mp3 -filter_complex "[0][1][2]amix=inputs=3:normalize=0,volume=0.9[a]" -map "[a]" mix.mp3' },
    ], done: false,
  },
  {
    step: 7, title: '导出', icon: '📦', goal: '导出横竖双版本 MP4（H.264/AAC）。',
    tools: ['剪映导出', 'FFmpeg 转码'],
    actions: ['横版 1920×1080（B站/视频号/YouTube）', '竖版 1080×1920（抖音/快手）', '文件名按前缀+日期+集数命名'],
    commands: [
      { label: 'FFmpeg 横版', cmd: 'ffmpeg -i master.mp4 -vf "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2" -c:v libx264 -crf 20 -c:a aac out_1080p.mp4' },
      { label: 'FFmpeg 竖版', cmd: 'ffmpeg -i master.mp4 -vf "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2" -c:v libx264 -crf 20 -c:a aac out_vertical.mp4' },
    ], done: false,
  },
  {
    step: 8, title: '发布', icon: '🚀', goal: '多平台发布（规范对照见「发布中心」Tab）。',
    tools: ['各平台创作者后台', '融媒宝（免费分发）', '蚁小二（排期分发）'],
    actions: ['按发布中心检查清单逐项自查', '封面按平台尺寸分别生成', '简介注明 AI 生成/剪辑标识'],
    commands: [], done: false,
  },
]

// 动效六路线对比（设计文档 §3.4）
export const SHADIAO_ANIM_ROUTES = [
  { route: '剪映', cost: '极低', batch: '低', use: '起步最快，V0.1 主力', recommend: true },
  { route: 'AE + Duik', cost: '高', batch: '低', use: '高质量骨骼动画', recommend: false },
  { route: 'PPT 动画', cost: '极低', batch: '低', use: '极简出片', recommend: false },
  { route: 'HTML/Canvas/SVG 程序化', cost: '中', batch: '高（CSV→自动 MP4）', use: 'V1.0 目标', recommend: true },
  { route: 'FFmpeg', cost: '中', batch: '高（批处理）', use: '后期/转码', recommend: false },
  { route: '模板站（万彩/来画/Canva）', cost: '低', batch: '低', use: '模板化，难程序化', recommend: false },
]

// 部位动效三手法（设计文档 §8.3）
export const SHADIAO_MOTION_TECHNIQUES = [
  { technique: 'A 部件关键帧', tools: '剪映（贴纸层旋转/位移关键帧）', cost: '最低', effect: '够「沙雕」', use: '沙雕动画主流，V0.1 推荐', recommend: true },
  { technique: 'B 骨骼动画', tools: 'AE+Duik / DragonBones（龙骨，免费）/ Spine（商业）', cost: '中', effect: '流畅', use: '复杂循环动作', recommend: false },
  { technique: 'C 逐帧', tools: 'Krita 逐帧绘制', cost: '最高', effect: '最自由', use: '短镜头爆发', recommend: false },
]

// 景别 ↔ 初始缩放映射（设计文档 §8.6）
export const SHADIAO_SHOT_SCALE = [
  { shot: '远景/全景', scale: '100%', compose: '整场景入画' },
  { shot: '中景', scale: '120%', compose: '人物腰部以上' },
  { shot: '近景/特写', scale: '150%', compose: '面部/道具局部' },
  { shot: '大特写', scale: '180%', compose: '眼睛/手部等极端局部' },
]
