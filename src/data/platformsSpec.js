// 沙雕动画模块 · 五平台发布规范静态数据（设计文档 §3.5 / §5）
// 数据来源：2026-09-28 调研报告（已核 URL 见各平台 source 字段）；官方未公开项明确标注「投稿前后台确认」，不编造数值。
export const SHADIAO_PLATFORMS = [
  {
    key: 'bilibili', name: 'B站', icon: '📺',
    hardRules: { titleLimit: '≤80 字符（标题字数上限）', category: '分区必选（tid：动画/生活/鬼畜等）', collection: '支持合集；一个合集最多 1000P', visibility: '公开/私密/定时发布；21 点后投稿次日审核' },
    fields: {
      duration: '普通投稿 ≤10h', ratio: '横屏 16:9 为主', resolution: '最高 4K（8K 需大会员）',
      cover: '1146×717，≤5MB', incentive: '创作激励：权益 LV3 + 信用 80',
      review: '「九不准」+ 社区规则；AI 生成内容需显著标识',
    },
    source: 'https://member.bilibili.com/studio/convention/content?index=2-1',
  },
  {
    key: 'douyin', name: '抖音', icon: '🎶',
    hardRules: { titleLimit: '≤55 字符（超出会被截断）', category: '可添加 2 个话题标签', collection: '合集上限 300 条', visibility: '公开/仅自己/好友可见；发布后可改权限' },
    fields: {
      duration: '普通账号 ≤15min（API 上限，投稿前后台确认）', ratio: '竖屏 9:16 主流', resolution: '≥720p',
      cover: '1080×1920', incentive: '中视频伙伴计划：5000 互动粉 + 20 条原创',
      review: '自律公约；2025 起整治「黑话烂梗」；音乐用平台曲库',
    },
    source: 'https://aweme.snssdk.com/falcon/fe_douyin_security_react/self_discipline_convention/?hide_nav_bar=1',
  },
  {
    key: 'kuaishou', name: '快手', icon: '🎬',
    hardRules: { titleLimit: '≤60 字符', category: '可选 1-3 个标签', collection: '支持合集', visibility: '公开/私密/仅好友；发布后可调整' },
    fields: {
      duration: '官方未公开（投稿前后台确认）', ratio: '9:16 / 16:9', resolution: '≥720p',
      cover: '官方未公开（投稿前后台确认）', incentive: '激励积分制（受邀/规则随版本调整）',
      review: '服务协议 + 社区自律公约；AI 内容标识',
    },
    source: 'https://security.kuaishou.com/notice/detail?4',
  },
  {
    key: 'wechat', name: '微信视频号', icon: '📱',
    hardRules: { titleLimit: '≤20 字（主标题）；可加 20 字描述', category: '选择 1 个分类（动态/旅游/资讯…）', collection: '无合集功能（可建话题）', visibility: '公开/仅朋友可见；发布后不可改可见性' },
    fields: {
      duration: '手机 3s–30min / PC 最长 2h', ratio: '16:9 / 9:16', resolution: '建议 1080p+',
      cover: '横 640×360 / 竖 720×1280', incentive: '门槛最低：100 有效粉丝 + 实名认证',
      review: '微信视频号运营规范；原创与版权声明',
    },
    source: 'https://help.wechat.com/cgi-bin/readtemplate?lang=zh_CN&t=weixin_agreement&s=video',
  },
  {
    key: 'youtube', name: 'YouTube', icon: '▶️',
    hardRules: { titleLimit: '≤100 字符', category: '描述 ≤5000 字符 + 最多 500 个标签', collection: '播放列表（可排序/协作者）', visibility: '公开/不公开/私密；发布后可改' },
    fields: {
      duration: '验证账号 ≤12h', ratio: '16:9；Shorts 9:16', resolution: '最高 8K',
      cover: '1280×720，≤2MB', incentive: 'YPP：1000 订阅 + 4000 小时',
      review: 'Community Guidelines；广告友好内容判定',
    },
    source: 'https://support.google.com/youtube/community-guidelines',
  },
]

// 发布检查清单（设计文档 §3.5；勾选持久化 key: shadiao_publish_check）
export const SHADIAO_PUBLISH_CHECKLIST = [
  { id: 'cover', label: '封面尺寸合规（B站 1146×717 / 抖音 1080×1920 / YouTube 1280×720）' },
  { id: 'ratio', label: '画面比例正确（横 16:9 或竖 9:16，按平台选择导出版本）' },
  { id: 'duration', label: '时长达标（B站/视频号普通档无短限；抖音/Shorts 注意上限）' },
  { id: 'ai_mark', label: '简介注明 AI 生成/剪辑标识（国内平台 2025 起要求）' },
  { id: 'review', label: '审核自查：不恶搞政治人物/先烈/英雄模范；角色足够抽象化' },
  { id: 'brand', label: '不使用真实品牌 Logo；不出现未经授权 IP 造型' },
  { id: 'music', label: '音乐用平台内置曲库或已授权素材（音效/BGM 授权类型已核对）' },
  { id: 'multi_cover', label: '多平台差异化封面备注（各平台尺寸不同，导出时分别生成）' },
]

// 分发工具（设计文档 §3.5）
export const SHADIAO_DISTRIBUTORS = [
  { name: '融媒宝', desc: '免费版支持多平台分发（50+ 平台矩阵）', url: 'https://www.rmeibao.com/buy' },
  { name: '蚁小二', desc: '多平台分发 + 排期（免费/付费档）', url: 'https://www.yixiaoer.cn/' },
]
