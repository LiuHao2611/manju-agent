// 沙雕动画模块 · edge-tts 音色清单（设计文档 §4.5 / §3.6）
export const SHADIAO_VOICES = [
  { id: 'zh-CN-XiaoxiaoNeural', label: '晓晓 · 温暖女声（默认）' },
  { id: 'zh-CN-XiaoyiNeural', label: '晓伊 · 活泼女声' },
  { id: 'zh-CN-YunxiNeural', label: '云希 · 少年男声' },
  { id: 'zh-CN-YunjianNeural', label: '云健 · 沉稳男声' },
  { id: 'zh-CN-YunyangNeural', label: '云扬 · 新闻男声' },
  { id: 'zh-CN-YunxiaNeural', label: '云夏 · 少年气' },
  { id: 'zh-CN-liaoning-XiaobeiNeural', label: '晓北 · 东北口音（魔性）' },
  { id: 'zh-CN-shaanxi-XiaoniNeural', label: '晓妮 · 陕西口音（魔性）' },
  { id: 'zh-HK-HiuMaanNeural', label: '晓曼 · 粤语女声' },
  { id: 'zh-TW-HsiaoChenNeural', label: '晓臻 · 台湾腔女声' },
  { id: 'en-US-AriaNeural', label: 'Aria · 英文女声' },
]

// 变声套路（Audacity/FFmpeg，供「配音音色」类目参考）
export const SHADIAO_VOICE_FX = [
  { name: '粗汉音', cmd: 'asetrate=44100*0.85,aresample=44100,atempo=1.15' },
  { name: '萝莉音', cmd: 'asetrate=44100*1.25,aresample=44100,atempo=0.8' },
  { name: '机器人音', cmd: 'vibrato=f=6:d=0.5' },
  { name: '鬼畜电音', cmd: 'asetrate=44100*0.5,aresample=44100' },
]
