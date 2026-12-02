// 验证：创意工坊·创作工作台「自由对话」（2026-09-17）
//   用户诉求：工作台要能像聊天一样自由对话；画面卡只把模型输出的提示词单独整理出来，
//   而**不是**强制模型输出固定 JSON。
// 断言：
//   ① AI 的自由回答（思考记录）**默认可见**，无需点展开；
//   ② 回答按可读排版渲染（小标题 / 字段标签 / 提示词代码块 + 一键复制）；
//   ③ 英文 CoT（reasoning）不顶替回答出现在正文里；
//   ④ 画面卡仍从自由回答里把提示词单独整理出来（.out-en）。
//   ⑤ 剧本 scope：散文正文直接可见，结尾 ```json 结构化数据在聊天流里**默认折叠**
//      （已在剧本卡整理），点开才看原文——不许把中间数据糊进聊天。
// 零模型成本：只 mock 会话列表/详情两条接口，其余走真实后端。
import { chromium } from 'playwright'

const FRONT = process.env.MANJU_FRONT || 'http://127.0.0.1:8099'
const SID = 'cs_mock_freechat'
const PROMPT_EN = 'A gargantuan primordial beast, a mountain-sized titan dragon with obsidian-black armored scales'
const COT = 'The user wants me to output the final JSON now. I have done that.'

const ANSWER = [
  '已按「主体 + 尺度参照 + 风格 + 光线氛围 + 构图 + 质量词」为你组装四组提示词。',
  '',
  '① 生物·山脉级泰坦龙兽',
  '',
  '英文提示词',
  '',
  '```',
  PROMPT_EN,
  '```',
  '',
  '中文对照',
  '',
  '一只巨硕的远古巨兽——山脉般大小的泰坦龙。',
  '',
  '使用建议：想要变体，优先换光线词（blue hour / aurora light）。',
].join('\n')

const NODE = {
  node_id: 'nd_mock1', session_id: SID, seq: 5, round_no: 1,
  node_type: '提示词产出', status: '完成',
  content_snapshot: {
    scope: 'image',
    answer: ANSWER,
    groups: [
      { title: '生物·山脉级泰坦龙兽', en: PROMPT_EN, zh: '一只巨硕的远古巨兽——山脉般大小的泰坦龙。', negative: 'low quality, jpeg artifacts' },
      { title: '建筑·巨像', en: 'A colossal stone idol towering over a drowned metropolis at dawn', zh: '黎明时分，淹没都市上方的巨像。', negative: '' },
    ],
    prompt_en: PROMPT_EN,
    prompt_zh: '一只巨硕的远古巨兽——山脉般大小的泰坦龙。',
    negative: 'low quality, jpeg artifacts',
    variants: ['A colossal stone idol towering over a drowned metropolis at dawn'],
    used_tags: [], missing_tags: [],
  },
}

const SESSION = {
  session_id: SID, title: '巨物·自由对话验证', mode: '主题', status: '已完成',
  round_no: 1, role_id: 'cr_builtin_painter', input: { text: '巨物' },
  nodes: [NODE],
  outputs: [],
  records: [
    { record_id: 'rc1', session_id: SID, seq: 1, round_no: 1, type: '用户',
      summary: '巨物', full_text: '巨物', time: '2026-09-17 10:00:00' },
    { record_id: 'rc2', session_id: SID, seq: 2, round_no: 1, type: '工具',
      summary: '查询「泰坦」→ 命中（5 条）', full_text: '{"hits":5}', tool_data: { hit: true } },
    { record_id: 'rc3', session_id: SID, seq: 3, round_no: 1, type: '思考',
      summary: '已按「主体 + 尺度参照 + 风格…」', full_text: ANSWER,
      reasoning: COT, duration_ms: 72700, model: 'glm-5-3-flash' },
    { record_id: 'rc4', session_id: SID, seq: 4, round_no: 1, type: '输出',
      summary: '产出完成（第 1 轮 · 命中 25 词 / 缺 3 词）', full_text: '' },
  ],
}

// ---- 第二个会话：剧本 scope（散文 + 结尾 ```json 结构化块）----
// 用户诉求延伸：结构化 JSON 只是「给下游的中间数据」，已在剧本卡里整理，
// 聊天流里必须默认折叠成一行小条（不许糊一大坨 JSON 刷屏）。
const SID2 = 'cs_mock_fold'
const JSON_BODY = JSON.stringify({
  logline: '雨夜裁缝铺，一个陌生人上门，改的不只是衣服。',
  beats: [{ name: '起', content: '雨夜打烊前，来客推门。' }],
  scenes: [{ no: 1, location: '裁缝铺', time: '雨夜', characters: ['裁缝', '陌生人'],
             action: '陌生人在门前抖落雨水，掏出一件无法修补的旧衣。', dialogue: '“能改吗？”' }],
  characters: [{ name: '裁缝', motivation: '守住手艺', trait: '寡言' }],
  used_tags: [{ zh: '雨夜', en: 'rainy night' }],
  missing_tags: [{ zh: '裁缝铺', en: '', category: '室内场景', reason: '故事核心场景', confidence: 0.85 }],
}, null, 2)
const PROSE_HEAD = ['好的，其实到目前为止，剩下的直接给成品。我的思路是：',
  '**先出第一季的剧情骨架，再把骨架拆成可拍的分场**。', '',
  '一、整体基调', '', '雨夜、剪刀、旧衣，克制而有余味。'].join('\n')
const PROSE_TAIL = '\n需要我把某一场展开成镜头分镜，随时说。'
const SCRIPT_ANSWER = PROSE_HEAD + '\n\n```json\n' + JSON_BODY + '\n```' + PROSE_TAIL + '\n'
const SESSION2 = {
  session_id: SID2, title: '雨夜·结构化折叠验证', mode: '主题', status: '已完成',
  round_no: 1, role_id: 'cr_builtin_writer', input: { text: '雨夜裁缝铺' },
  nodes: [], outputs: [],
  records: [
    { record_id: 'rc1', session_id: SID2, seq: 1, round_no: 1, type: '用户',
      summary: '雨夜裁缝铺', full_text: '雨夜裁缝铺' },
    { record_id: 'rc2', session_id: SID2, seq: 2, round_no: 1, type: '思考',
      summary: '先出第一季的剧情骨架，再把骨架拆成可拍的分场', full_text: SCRIPT_ANSWER,
      duration_ms: 160100, model: 'glm-5-3-flash' },
    { record_id: 'rc3', session_id: SID2, seq: 3, round_no: 1, type: '输出',
      summary: '产出完成（第 1 轮）', full_text: '' },
  ],
}

function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const fx = (data) => JSON.stringify({ code: 0, data, message: '', timestamp: Date.now() })

const browser = await chromium.launch({ headless: true })
const ctx = await browser.newContext({ ignoreHTTPSErrors: true, ignoreHTTPCache: true })
const page = await ctx.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))

try {
  // 只拦会话列表/详情两条；其余（角色/技能/上下文等）走真实后端，降低 mock 面
  await page.route('**/api/v1/creative/**', async (route) => {
    const u = route.request().url()
    if (/\/creative\/session\/list/.test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json',
        body: fx({ items: [
          { session_id: SID, title: SESSION.title, mode: SESSION.mode,
            status: SESSION.status, role_id: SESSION.role_id, updated_at: '2026-09-17 10:00:00' },
          { session_id: SID2, title: SESSION2.title, mode: SESSION2.mode,
            status: SESSION2.status, role_id: SESSION2.role_id, updated_at: '2026-09-17 09:00:00' },
        ] }) })
    }
    if (new RegExp('/creative/session/' + SID2 + '(\\?|$)').test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({ session: SESSION2 }) })
    }
    if (new RegExp('/creative/session/' + SID + '(\\?|$)').test(u)) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: fx({ session: SESSION }) })
    }
    return route.fallback()
  })

  await page.goto(FRONT + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think', { timeout: 20000 })

  // ① AI 自由回答默认可见（无需点展开）
  await page.waitForSelector('.th-answer', { timeout: 10000 })
  assert(await page.locator('.th-answer').first().isVisible(), 'AI 自由回答应默认可见')
  const answerText = await page.locator('.th-answer').first().innerText()

  // ③ 英文 CoT 不得出现在回答正文（不顶替回答）
  assert(!answerText.includes('The user wants me to output the final JSON'),
    '英文 CoT 不应顶替回答出现在正文')

  // ② 排版：小标题 / 字段标签 / 提示词代码块
  assert(await page.locator('.th-answer .md-h').count() >= 1, '应有小标题（①/一、等）')
  assert(await page.locator('.th-answer .md-label').count() >= 1, '应有字段标签（英文提示词/中文对照）')
  assert(await page.locator('.th-answer .md-code').count() >= 1, '提示词应渲染成代码块')
  const codeText = await page.locator('.th-answer .md-code pre').first().innerText()
  assert(codeText.includes('titan dragon'), '代码块应含提示词正文')
  assert(await page.locator('.th-answer .md-code-copy').count() >= 1, '代码块应有一键复制按钮')

  // ④ 画面卡仍把提示词单独整理出来
  await page.waitForSelector('.wb-output', { timeout: 10000 })
  const collapsed = await page.locator('.wb-output').evaluate((el) => el.classList.contains('collapsed'))
  assert(collapsed === false, '画面卡应默认展开')
  const outEn = await page.locator('.wb-output pre.out-en, .wb-output .out-en').first().innerText()
  assert(outEn.includes('titan dragon'), '画面卡应提取出英文提示词（.out-en）')

  // ⑤ 剧本 scope：散文正文直接可见，结尾 ```json 结构化数据在聊天流里默认折叠
  await page.locator('.wb-top .wb-btn', { hasText: '会话库' }).first().click()
  await page.locator('.wb-lib').waitFor({ state: 'visible', timeout: 10000 })
  await page.locator('.lib-item', { hasText: SESSION2.title }).first().click()
  await page.waitForSelector('.md-json-bar', { timeout: 10000 })
  assert(await page.locator('.md-json-bar').first().isVisible(), '结构化数据应有一条折叠小条')
  assert((await page.locator('.md-json-bar').first().innerText()).includes('结构化数据'),
    '折叠条文案应说明这是结构化数据')
  assert(await page.locator('.md-json-body').count() === 0, '结构化数据应默认折叠（不得直接糊 JSON）')
  const scText = await page.locator('.th-answer').first().innerText()
  assert(scText.includes('先出第一季的剧情骨架'), '散文正文应直接可见')
  assert(scText.includes('随时说'), '散文结尾应直接可见')
  assert(!scText.includes('"logline"'), '折叠时聊天流里不应出现 JSON 原文（"logline"）')
  await page.locator('.md-json-bar').first().click()
  await page.waitForSelector('.md-json-body', { timeout: 5000 })
  const jb = await page.locator('.md-json-body').first().innerText()
  assert(jb.includes('"logline"'), '点开后应能看到结构化数据原文')
  console.log('· 结构化数据默认折叠、点开可见：ok')

  assert(errors.length === 0, '页面不应有 JS 错误: ' + errors.join(' | '))
  console.log(`FREE_CHAT_OK answerLen=${answerText.length} codeLen=${codeText.length}`)
  await browser.close()
} catch (e) {
  console.error('VERIFY FAIL:', e.message)
  if (errors.length) console.error('pageerrors:', errors.join(' | '))
  try { await browser.close() } catch (_) {}
  process.exit(1)
}
