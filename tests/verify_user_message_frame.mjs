// 验收：历史/实时会话「用户消息气泡」渲染修复
// 背景：打开已有会话（历史 replay 路径）时，server 旧实现把 user_message_chunk 标 isMeta:True，
// 前端 SDK 仅做请求关联、不渲染气泡 → 用户消息"消失"（截图"上一条消息被顶上去/滚不下来"真因）。
// 修复：replay 的 user_message_chunk 改为非 meta 真实消息，官方渲染器正常画出用户气泡。
//
// 约定：测试前需先起服务（web_app.py 拉起 8900，或 server.py 直起 8900），与现有验收脚本一致。
// 断言：
//  1) 打开「鹅鹅鹅，曲项向天歌」历史会话：至少 1 个用户帧(.cr-frame--right) + 1 个助手帧(.cr-frame--left)
//  2) 用户帧文本含「鹅鹅鹅，曲项向天歌」；助手帧文本含咏鹅回复（回复关联未回归）
//  3) 发送新消息后：用户帧 +1（实时乐观渲染生效）、助手回复 +1
//  4) 全程无未捕获 JS 错误
import { chromium } from 'playwright'

const APP = 'http://127.0.0.1:8900/app'
const CID_TITLE = '鹅鹅鹅，曲项向天歌'
const assert = (c, m) => { if (!c) throw new Error('ASSERT FAIL: ' + m) }
const log = (...a) => console.log(...a)

const browser = await chromium.launch()
let code = 0
try {
  const ctx = await browser.newContext({ viewport: { width: 1120, height: 700 }, ignoreHTTPCache: true })
  const page = await ctx.newPage()
  const errs = []
  page.on('pageerror', e => errs.push(String(e && e.message ? e.message : e)))

  await page.goto(APP, { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('._titleStatic_1ufy3_120', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(1500)

  // 打开历史会话（鹅鹅鹅）
  const titleLoc = page.locator('._titleStatic_1ufy3_120', { hasText: CID_TITLE }).first()
  assert(await titleLoc.count(), '未找到「鹅鹅鹅」会话标题')
  try { await titleLoc.click({ timeout: 4000, force: true }) } catch (e) { throw new Error('点击会话失败: ' + e.message) }
  try { await page.waitForSelector('.cr-message-list__content', { timeout: 12000 }) } catch {}
  await page.waitForTimeout(3500)

  const snap = () => page.evaluate(() => {
    const list = document.querySelector('.cr-message-list__content')
    if (!list) return { found: false }
    const frames = Array.from(list.querySelectorAll('.cr-frame'))
    const right = frames.filter(f => f.className.toString().includes('--right'))
    const left = frames.filter(f => f.className.toString().includes('--left'))
    return {
      found: true,
      right: right.length, left: left.length,
      userText: right.map(f => f.textContent || '').join(' '),
      agentText: left.map(f => f.textContent || '').join(' '),
      bodyHasUser: document.body.innerHTML.includes('鹅鹅鹅，曲项向天歌'),
    }
  })

  const before = await snap()
  log('历史会话打开后:', JSON.stringify(before))
  assert(before.found, '消息列表未渲染')
  assert(before.right >= 1, `用户气泡未渲染（right=${before.right}）`)
  assert(before.left >= 1, `助手气泡未渲染（left=${before.left}）`)
  assert(before.bodyHasUser && before.userText.includes('鹅鹅鹅，曲项向天歌'), '用户气泡文本缺失')
  assert(before.agentText.includes('白毛浮绿水'), '助手回复文本异常（回复关联可能回归）')

  // 实时发送第二条消息
  const input = await (async () => {
    for (const sel of ['textarea', '[contenteditable="true"]', 'div[role="textbox"]', '.cr-input textarea']) {
      const loc = page.locator(sel).first()
      if (await loc.count()) return loc
    }
    return null
  })()
  assert(input, '未找到输入框')
  await input.click()
  await input.type('第二条实时测试消息', { delay: 20 })
  await page.keyboard.press('Enter')
  await page.waitForTimeout(6000)

  const after = await snap()
  log('发送后:', JSON.stringify(after))
  assert(after.right === before.right + 1, `实时发送后用户帧未 +1（${before.right}->${after.right}）`)
  assert(after.left === before.left + 1, `实时发送后助手帧未 +1（${before.left}->${after.left}）`)

  assert(errs.length === 0, '存在未捕获 JS 错误: ' + errs.join(' | '))
  log('✓ 通过：历史/实时用户气泡均渲染、回复关联无回归、无 JS 错误')
  await ctx.close()
} catch (e) {
  code = 1
  console.error('✗ ' + (e && e.message ? e.message : e))
} finally {
  await browser.close()
}
process.exit(code)
