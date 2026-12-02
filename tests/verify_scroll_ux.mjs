// 验证：创意工坊创作工作台 · 交互与滚动体验优化（2026-09-10）
//   ① 思考流/两侧滚动不再互相穿透（overscroll-behavior: contain）
//   ② 两侧栏卡片有温和吸附（scroll-snap-type: y proximity + scroll-snap-align: start）
//      思考流本身去掉吸附，避免滚轮顿挫
//   ③ 暗色细滚动条（scrollbar-width: thin + WebKit 细条）
//   ④ 人性化焦点环（:focus-visible）
//   ⑤ 顶部主题输入框移除，底部出现大 textarea 对话输入栏（参考文生图 PromptTextarea）
//   ⑥ 「跟随最新」控件已删除，自动跟随保持内部默认开启
//   ⑦ 成品区（剧本卡）展开为底部浮层，不影响思考流高度
//   ⑧ 创作设置入口移到底部输入栏上方，弹窗改为自研 mask/dialog（z-index 3000）
//
// 双层断言（机器判定 + 非零退出）：
//   A. 源码静态断言：CSS 优化块、底部输入栏结构、浮层结构、自研弹窗已落地
//   B. 行为/计算样式断言：真实 DOM 的 computedStyle 与结构命中上述规则
import { chromium } from 'playwright'
import { readFileSync } from 'fs'

const BASE = 'http://127.0.0.1:8099'
const SRC = 'd:/AI/manju_agent/src/components/creative/Workbench.vue'
const errors = []
function assert(c, m) { if (!c) throw new Error('ASSERT FAIL: ' + m) }

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage()
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()) })
page.on('pageerror', (e) => errors.push(String(e)))

try {
  await page.goto(BASE + '/creative', { waitUntil: 'networkidle', timeout: 30000 })
  await page.waitForSelector('.think-list', { timeout: 15000 })
  await page.waitForSelector('.wb-left', { timeout: 15000 })
  await page.waitForSelector('.wb-card', { timeout: 15000 })

  // ---- A. 源码静态断言 ----
  const src = readFileSync(SRC, 'utf8')
  assert(/scroll-snap-type:\s*y proximity/.test(src), '源码应保留 scroll-snap-type: y proximity（现仅用于两侧栏）')
  assert(/overscroll-behavior:\s*contain/.test(src), '源码应含 overscroll-behavior: contain')
  assert(/scroll-snap-align:\s*start/.test(src), '源码应含 scroll-snap-align: start')
  assert(/scrollbar-width:\s*thin/.test(src), '源码应含 scrollbar-width: thin（Firefox 细滚动条）')
  assert(/::-webkit-scrollbar-thumb/.test(src), '源码应含 WebKit ::-webkit-scrollbar-thumb（暗色细条）')
  // 流式跟随仍瞬时（smooth=false 默认），不与 snap 冲突
  const sIdx = src.indexOf('function scrollLatest(')
  assert(sIdx > 0 && /behavior:\s*smooth\s*\?\s*'smooth'\s*:\s*'auto'/.test(src.slice(sIdx, sIdx + 260)),
    'scrollLatest 应支持 smooth 参数（流式默认 auto，手动平滑）')
  // 底部大 textarea 输入栏：顶部主题输入框移除，首次输入移到底部
  assert(/class="wb-chat"/.test(src), '源码应新增 .wb-chat 底部对话输入栏')
  assert(/class="chat-box/.test(src), '源码应新增 .chat-box 大输入框容器')
  assert(/class="chat-area"/.test(src), '源码应新增 .chat-area textarea')
  assert(/v-model="text"/.test(src) && /v-model="refineText"/.test(src),
    '底部 textarea 应分别绑定 text（首次）与 refineText（追问）')
  assert(!/wb-top[\s\S]{0,120}wb-input/.test(src),
    '顶部工具栏内不应再存在 .wb-input 主题输入框')
  // 跟随最新控件已删除
  assert(!/class="follow"/.test(src), '源码中不应再存在 .follow 跟随最新控件')
  assert(!/class="follow-pin"/.test(src), '源码中不应再存在 .follow-pin 跟随最新按钮')
  // 成品区浮层
  assert(/\.out-body\s*\{[^}]*position:\s*absolute/.test(src), '成品区 .out-body 应为 absolute 浮层')
  // 创作设置改为自研弹窗且入口在底部
  assert(/class="chat-toolbar"/.test(src), '源码应新增 .chat-toolbar 底部工具条')
  assert(/class="wb-mask"/.test(src) && /setupOpen/.test(src), '创作设置应改用自研 .wb-mask 弹窗')
  assert(!/<el-dialog[^>]*creative-setup-dialog/.test(src), '创作设置不应再使用 el-dialog')

  // ---- B. 计算样式断言（真实渲染生效）----
  const r = await page.evaluate(() => {
    const list = document.querySelector('.think-list')
    const left = document.querySelector('.wb-left')
    const right = document.querySelector('.wb-right')
    const card = document.querySelector('.wb-card')
    const chat = document.querySelector('.wb-chat')
    const chatBox = document.querySelector('.chat-box')
    const chatArea = document.querySelector('.chat-area')
    const topInput = document.querySelector('.wb-top .wb-input')
    const outBody = document.querySelector('.out-body')
    const cs = (el) => getComputedStyle(el)
    return {
      listOver: cs(list).overscrollBehavior,
      leftSnap: cs(left).scrollSnapType,
      leftOver: cs(left).overscrollBehavior,
      rightSnap: right ? cs(right).scrollSnapType : 'no-right',
      // .wb-card 是真实渲染（带 scoped data-v），可验证 scroll-snap-align 生效。
      cardSnap: card ? cs(card).scrollSnapAlign : 'no-card',
      // 底部输入栏
      hasChat: !!chat,
      hasChatBox: !!chatBox,
      hasChatArea: !!chatArea,
      topInputCount: document.querySelectorAll('.wb-top .wb-input').length,
      chatPlaceholder: chatArea ? chatArea.placeholder : '',
      chatBoxRadius: chatBox ? cs(chatBox).borderRadius : '',
      chatBoxBorderColorFocus: chatBox ? cs(chatBox).borderColor : '',
      // 跟随最新/工具条/浮层
      hasFollow: !!document.querySelector('.follow, .follow-pin'),
      hasChatToolbar: !!document.querySelector('.chat-toolbar'),
      hasOutput: !!document.querySelector('.wb-output'),
      outBodyPosition: outBody ? cs(outBody).position : 'no-body',
    }
  })

  // Chrome 把 `y proximity` 规范化为 computed 'y'（proximity 是 axis 后的默认 strictness，会省略输出）；
  // 两者都代表 proximity 吸附生效。
  const isProx = (v) => v === 'y proximity' || v === 'y'
  assert(r.listOver === 'contain',
    `思考流容器应 overscroll-behavior: contain（防滚动穿透，got ${r.listOver}）`)
  assert(isProx(r.leftSnap),
    `左栏应 scroll-snap-type: y proximity（got ${r.leftSnap}）`)
  assert(r.leftOver === 'contain',
    `左栏应 overscroll-behavior: contain（got ${r.leftOver}）`)
  if (r.rightSnap !== 'no-right')
    assert(isProx(r.rightSnap), `右栏应 scroll-snap-type: y proximity（got ${r.rightSnap}）`)
  assert(r.cardSnap === 'start',
    `侧栏卡片应 scroll-snap-align: start（got ${r.cardSnap}）`)
  // 底部输入栏结构（当前会话可能已有 output，显示追问状态）
  assert(r.hasChat, '应渲染 .wb-chat 底部对话输入栏')
  assert(r.hasChatBox, '应渲染 .chat-box 大输入框容器')
  assert(r.hasChatArea, '应渲染 .chat-area textarea')
  assert(r.topInputCount === 0, `顶部不应再存在主题输入框（got ${r.topInputCount}）`)
  assert(r.chatBoxRadius === '14px', `大输入框容器圆角应为 14px（got ${r.chatBoxRadius}）`)
  assert(!r.hasFollow, '页面上不应再出现「跟随最新」控件')
  assert(r.hasChatToolbar, '底部输入栏上方应出现 .chat-toolbar 工具条')
  if (r.hasOutput) {
    assert(r.outBodyPosition === 'absolute', `成品区 .out-body 应为 absolute（got ${r.outBodyPosition}）`)
  }

  // 成品区展开不应改变思考流高度（浮层在上层）
  if (r.hasOutput) {
    const beforeHeight = await page.evaluate(() => document.querySelector('.think-list').clientHeight)
    await page.click('.wb-output .out-toggle')
    await page.waitForTimeout(200)
    const after = await page.evaluate(() => {
      const list = document.querySelector('.think-list')
      const out = document.querySelector('.wb-output')
      const body = document.querySelector('.out-body')
      return {
        listHeight: list.clientHeight,
        expanded: !!out && !out.classList.contains('collapsed'),
        bodyVisible: body ? getComputedStyle(body).display !== 'none' : false,
        bodyPosition: body ? getComputedStyle(body).position : 'none',
      }
    })
    assert(after.listHeight === beforeHeight, `成品区展开不应改变思考流高度（${beforeHeight} -> ${after.listHeight}）`)
    assert(after.expanded, '点击后成品区应处于展开态')
    assert(after.bodyVisible, '展开后 .out-body 应可见')
    assert(after.bodyPosition === 'absolute', '.out-body 应为 absolute 浮层')
    // 恢复折叠，避免遮挡后续操作
    await page.click('.wb-output .out-toggle')
    await page.waitForTimeout(200)
  }

  // 点击「＋新创作」进入首次输入状态，验证主题输入已融合到底部
  await page.click('.wb-btn.primary:has-text("新创作")')
  await page.waitForTimeout(300)
  const first = await page.evaluate(() => {
    const box = document.querySelector('.chat-box')
    const area = document.querySelector('.chat-area')
    return {
      isFirst: box ? box.classList.contains('is-first') : false,
      placeholder: area ? area.placeholder : '',
      hasStartBtn: !!document.querySelector('.chat-send'),
    }
  })
  assert(first.isFirst, '新创作后 .chat-box 应带 .is-first，表示首次输入状态')
  assert(/创作主题|创作方向/.test(first.placeholder), `首次底部输入框 placeholder 应提示创作主题/方向（got ${first.placeholder}）`)
  assert(first.hasStartBtn, '首次状态应显示「开始创作」发送按钮')

  // 创作设置入口在底部输入栏上方，弹窗为自研 mask/dialog
  await page.click('.chat-toolbar button:has-text("创作设置")')
  await page.waitForSelector('.wb-mask', { timeout: 3000 })
  const setup = await page.evaluate(() => {
    const mask = document.querySelector('.wb-mask')
    const dialog = document.querySelector('.creative-setup-dialog')
    return {
      maskVisible: !!mask && getComputedStyle(mask).display !== 'none',
      dialogVisible: !!dialog && getComputedStyle(dialog).display !== 'none',
      maskZIndex: mask ? parseInt(getComputedStyle(mask).zIndex) || 0 : 0,
    }
  })
  assert(setup.maskVisible, '点击创作设置应显示自研 mask')
  assert(setup.dialogVisible, '创作设置弹窗应可见')
  assert(setup.maskZIndex >= 3000, `mask z-index 应 ≥ 3000（got ${setup.maskZIndex}）`)

  // 从创作设置打开「角色」时，应关闭创作设置 mask，再打开角色编辑器，避免被盖住
  await page.click('.creative-setup-dialog button:has-text("角色")')
  await page.waitForTimeout(300)
  const afterRole = await page.evaluate(() => ({
    setupClosed: !document.querySelector('.creative-setup-dialog'),
    roleEditorOpen: !!document.querySelector('.re-mask'),
  }))
  assert(afterRole.setupClosed, '打开角色编辑器前应先关闭创作设置弹窗')
  assert(afterRole.roleEditorOpen, '角色编辑器应正常打开')
  // 关闭角色编辑器，恢复干净状态
  await page.click('.re-head button')
  await page.waitForTimeout(200)

  // 测试对话同理：从创作设置打开时先关闭创作设置
  await page.click('.chat-toolbar button:has-text("创作设置")')
  await page.waitForTimeout(300)
  const setupReopened = await page.evaluate(() => !!document.querySelector('.wb-mask'))
  assert(setupReopened, '再次打开创作设置应显示 mask')
  await page.click('.creative-setup-dialog button:has-text("测试对话")')
  await page.waitForTimeout(300)
  const afterTest = await page.evaluate(() => ({
    setupClosed: !document.querySelector('.creative-setup-dialog'),
    testDialogOpen: !!document.querySelector('.wb-dialog'),
  }))
  assert(afterTest.setupClosed, '打开测试对话前应先关闭创作设置弹窗')
  assert(afterTest.testDialogOpen, '测试对话弹窗应正常打开')
  await page.click('.wb-dialog button:has-text("✕")')
  await page.waitForTimeout(200)

  console.log('SCROLL_UX_OK')
} catch (e) {
  console.error('SCROLL_UX_FAIL:', e.message)
  if (errors.length) console.error('页面错误:', errors.slice(0, 5).join(' | '))
  process.exitCode = 1
} finally {
  await browser.close()
}