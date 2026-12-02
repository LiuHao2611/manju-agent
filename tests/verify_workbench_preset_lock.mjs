/**
 * 创意工坊 · 顶部预设锁定 端到端验收（2026-09-17 用户要求）
 * ---------------------------------------------------------------
 * 需求原文：「打开项目或者新建项目已经对话后，对顶部的预设选项进行锁定，但是不锁定模型选择。」
 *
 * 语义依据（与后端一致）：预设是**会话级**的 —— POST /creative/session/{sid}/start 把 role_id + mode
 * 写进会话行，之后 /refine 一律按会话绑定的角色拼 system prompt（server/creative/agent.py），
 * 所以会话一旦「已经对话」，前台若不锁住预设，就会出现「界面换了角色、实际链路没换」的假象。
 *
 * 机器判定：全部断言 + 非零退出码（PRESET_LOCK_OK / PRESET_LOCK_FAIL）。
 * 零模型调用：只用 会话 列表/详情/新建/改状态·模式/删除 这些纯数据接口。
 * 数据安全：只创建/删除本次自己造的会话；全程不改用户会话的标题/状态语义值，
 *          结束时把「最新会话」的位置还原回测试前的那个。
 *
 * 覆盖：
 *   [1] 新建（草稿、无对话）：预设**不锁** —— 无锁定徽标、角色下拉可展开、模式可改
 *   [2] 只有画布节点、还没有任何对话：仍**不锁**（边界：锁的是"已经对话"，不是"有点数据"）
 *   [3] 会话状态已非草稿（打开历史会话）：预设**锁定** —— 徽标出现、角色下拉打不开、模式被禁用
 *   [4] 真实历史会话（有 records + 绑定角色）：预设**锁定**，且技能在底部「＋」展开器回填为该会话真正用的角色
 *   [5] 锁定态下模型下拉**依然可选可切换**（用户明确要求：不锁模型）
 *   [6] 点锁定徽标 → 弹「预设已锁定」→「新建会话」→ 预设解锁
 *   [7] 全程无 JS 报错
 *
 * 用法：node tests/verify_workbench_preset_lock.mjs
 */
import { chromium } from 'playwright'

const BASE = process.env.MANJU_WEB || 'http://127.0.0.1:8099'
const API = process.env.MANJU_API || 'http://127.0.0.1:7788/api/v1'

let pass = 0
const fails = []
function check(cond, msg) {
  if (cond) { pass++; console.log('  ✓ ' + msg) } else { fails.push(msg); console.log('  ✗ ' + msg) }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const uniq = (arr) => Array.from(new Set(arr))

async function jget(page, path) {
  const r = await page.request.get(API + path)
  const b = await r.json().catch(() => ({}))
  return b && b.data !== undefined ? b.data : b
}
async function jpost(page, path, body) {
  const r = await page.request.post(API + path, { data: body || {} })
  const b = await r.json().catch(() => ({}))
  return b && b.data !== undefined ? b.data : b
}
async function jpatch(page, path, body) {
  const r = await page.request.patch(API + path, { data: body || {} })
  const b = await r.json().catch(() => ({}))
  return b && b.data !== undefined ? b.data : b
}

// —— DOM 探针 ——
const hasLockBadge = (page) => page.locator('.preset-lock').count().then((n) => n > 0)
const presetsLockedAttr = (page) => page.locator('.wb-presets.locked').count().then((n) => n > 0)
async function roleDisabled(page) {
  return await page.locator('.su-role').evaluate((el) => {
    if (el.classList.contains('is-disabled')) return true
    const w = el.querySelector('.el-select__wrapper')
    if (w && w.classList.contains('is-disabled')) return true
    const i = el.querySelector('input')
    return !!(i && i.disabled)
  })
}
const modeDisabled = (page) => page.locator('.wb-select').isDisabled()
async function modelDisabled(page) {
  return await page.locator('.su-model.top').evaluate((el) => {
    if (el.classList.contains('is-disabled')) return true
    const i = el.querySelector('input')
    return !!(i && i.disabled)
  })
}
// 下拉能否展开（:teleported="false" → 下拉挂在各自 el-select 内部）
async function openDropdown(page, rootSel, force) {
  // 先等元素稳定 + 用键盘收掉可能残留的下拉，避免点在新渲染过程中落空
  const el = page.locator(rootSel).first()
  await el.waitFor({ state: 'visible', timeout: 4000 }).catch(() => {})
  await sleep(300)
  let ok = false
  for (let i = 0; i < 2 && !ok; i++) {
    await page.keyboard.press('Escape')
    await sleep(200)
    await el.click(force ? { force: true, timeout: 3000 } : { timeout: 4000 }).catch(() => {})
    await sleep(700)
    ok = (await page.locator(rootSel + ' .el-select-dropdown__item:visible').count()) > 0
  }
  return ok
}
const dropdownVisible = (page, rootSel) =>
  page.locator(rootSel + ' .el-select-dropdown:visible').count().then((n) => n > 0)
async function closeDropdowns(page) {
  await page.keyboard.press('Escape')
  // 点空白区（思考流中部），避开任何按钮/热区，确保下拉收起
  await page.mouse.click(720, 700)
  await sleep(300)
}
async function waitLockState(page, locked, ms = 8000) {
  const t0 = Date.now()
  while (Date.now() - t0 < ms) {
    if ((await hasLockBadge(page)) === locked) return true
    await sleep(150)
  }
  return false
}
const titleOf = (page) => page.locator('.wb-title').inputValue()

const created = []          // 本次测试创建的会话（结束时清理）
async function open(page) {
  await page.goto(BASE + '/creative', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.wb-top', { timeout: 15000 })
  await page.waitForSelector('.su-role', { timeout: 15000 })
  await sleep(1800)
}

async function main() {
  const browser = await chromium.launch()
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  // 预置「最近使用模型」：本环境后端模型列表可能为空，这样模型下拉在任何环境都有可选项，
  // 才能真正验证「锁定态下模型仍可切换」（只作用于测试上下文，不影响用户浏览器）。
  await ctx.addInitScript(() => {
    localStorage.setItem('wn_creative_recent_models', JSON.stringify(['verify-model-A', 'verify-model-B']))
    localStorage.setItem('wn_creative_chat_model', 'verify-model-A')
  })
  const page = await ctx.newPage()
  const jsErrors = []
  page.on('pageerror', (e) => jsErrors.push(String(e && e.message ? e.message : e)))
  page.on('console', (m) => { if (m.type() === 'error') jsErrors.push('console: ' + m.text()) })

  const listOf = async () => (await jget(page, '/creative/session/list?status=&limit=50')).items || []
  const stamp = Date.now()
  let newestBefore = null

  try {
    const list0 = await listOf()
    newestBefore = list0[0] ? list0[0].session_id : null

    // ---------- 准备：一个全新的空会话（确定性成为「最新会话」→ 页面自动载入它）----------
    const s1 = await jpost(page, '/creative/session/create', { title: '预设锁定验证_' + stamp, mode: '自由' })
    const sid1 = s1.session_id || s1.session?.session_id
    if (!sid1) throw new Error('创建测试会话失败（后端未返回 session_id）')
    created.push(sid1)

    // ---------- [1] 新建（草稿、无对话）：预设不锁 ----------
    await open(page)
    check((await titleOf(page)).trim() === '预设锁定验证_' + stamp, '[1] 自动载入的正是本次新建的空会话')
    check(!(await hasLockBadge(page)), '[1] 空会话：无「预设已锁定」徽标')
    check(!(await presetsLockedAttr(page)), '[1] 空会话：.wb-presets 不带 locked')
    check(!(await roleDisabled(page)), '[1] 空会话：角色下拉未禁用')
    check(await openDropdown(page, '.su-role'), '[1] 空会话：角色下拉可展开')
    await closeDropdowns(page)
    check(!(await modeDisabled(page)), '[1] 空会话：模式下拉可改')
    check(!(await modelDisabled(page)), '[1] 空会话：模型下拉未禁用')

    // ---------- [2] 只有画布节点、还没有任何对话：仍不锁（边界）----------
    await jpost(page, '/creative/session/' + sid1 + '/tag_change', { added: [{ zh: '验证词', en: 'verify', category: '测试' }] })
    await open(page)
    check(!(await hasLockBadge(page)), '[2] 仅画布节点、无对话记录：仍不锁预设')
    check(!(await roleDisabled(page)), '[2] 仅画布节点：角色下拉仍可用')

    // ---------- [3] 状态已非草稿（打开历史会话）：预设锁定 ----------
    await jpatch(page, '/creative/session/' + sid1, { status: '已完成' })
    await open(page)
    check(await waitLockState(page, true), '[3] 历史会话（已完成）：出现「预设已锁定」徽标')
    check(await presetsLockedAttr(page), '[3] 历史会话：.wb-presets.locked 生效')
    check(await roleDisabled(page), '[3] 历史会话：角色下拉被禁用')
    check(!(await openDropdown(page, '.su-role', true)), '[3] 历史会话：点角色下拉展不开（真的锁住）')
    check(await modeDisabled(page), '[3] 历史会话：模式下拉被禁用')
    const badgeText = (await page.locator('.preset-lock').innerText()).trim()
    check(badgeText.includes('预设已锁定'), '[3] 徽标文案含「预设已锁定」（实际：' + badgeText + '）')

    // ---------- [5] 锁定态下模型下拉依旧可用、可切换（用户明确要求不锁模型）----------
    check(!(await modelDisabled(page)), '[5] 锁定态：模型下拉未被禁用')
    check((await page.locator('.wb-presets.locked .su-model').count()) === 0,
      '[5] 模型下拉不属于被锁的预设区（不在 .wb-presets.locked 内）')
    await page.locator('.su-model.top').first().click({ timeout: 4000 }).catch(() => {})
    await sleep(750)
    check(await dropdownVisible(page, '.su-model.top'), '[5] 锁定态：模型下拉可展开')
    const modelOpts = await page.locator('.su-model.top .el-select-dropdown__item:visible').count()
    check(modelOpts > 0, '[5] 锁定态：模型下拉有可选模型（' + modelOpts + ' 项）')
    if (modelOpts > 0) {
      await page.locator('.su-model.top .el-select-dropdown__item:visible').filter({ hasText: 'verify-model-B' }).first().click()
      await sleep(400)
      const picked = await page.evaluate(() => localStorage.getItem('wn_creative_chat_model'))
      check(picked === 'verify-model-B', '[5] 锁定态：模型可真的切换（选中 verify-model-B，实际 ' + picked + '）')
    } else {
      console.log('  ! SKIP [5] 切换断言：该环境模型下拉无选项')
    }
    await closeDropdowns(page)

    // ---------- [4] 真实历史会话（有对话记录 + 绑定角色）：锁定且 chips 回填 ----------
    const roles = (await jget(page, '/creative/roles')).items || []
    const skills = (await jget(page, '/creative/skills')).items || []
    const skName = new Map(skills.map((s) => [s.skill_id, s.name]))
    const roleMap = new Map(roles.map((r) => [r.role_id, r]))
    const all = await listOf()
    let cand = null, candRole = null
    for (const s of all) {
      const role = roleMap.get(s.role_id)
      if (!role || !(role.skills_json || []).length) continue
      const d = await jget(page, '/creative/session/' + s.session_id)
      const sess = (d && d.session) || {}
      if ((sess.records || []).length > 0) { cand = sess; candRole = role; break }
    }
    if (!cand) {
      console.log('  ! SKIP [4]：库里没有「有对话记录 + 绑定角色」的历史会话，无法验证 chips 回填')
    } else {
      // 让这条真实会话成为「最新」→ 页面自动载入它（不改任何语义字段，只刷新 updated_at）
      await jpatch(page, '/creative/session/' + cand.session_id, { mode: cand.mode })
      await open(page)
      const openTitle = (await titleOf(page)).trim()
      check(openTitle === String(cand.title || '').trim(),
        '[4] 自动载入的正是目标历史会话（title=' + openTitle + '）')
      check(await waitLockState(page, true), '[4] 打开历史会话后：预设锁定')
      check(await roleDisabled(page), '[4] 打开历史会话后：角色下拉被禁用')
      check(await modeDisabled(page), '[4] 打开历史会话后：模式下拉被禁用')
      check(!(await modelDisabled(page)), '[4] 打开历史会话后：模型下拉依然可用')
      // [4] 技能已下沉到底部输入框「＋」展开器（2026-09-21 用户要求：顶部栏不再显示技能）。
      // 验证预设锁定的历史会话仍能在「＋」弹层内看到该会话角色的技能（回填语义不变，只是位置迁移）。
      const cbPlus = page.locator('.chat-box .cb-plus')
      check(await cbPlus.count() > 0, '[4] 底部输入框存在「＋」技能展开器')
      if (await cbPlus.count() > 0) {
        await cbPlus.first().click()
        await page.waitForSelector('.sk-pop', { timeout: 4000 })
        const expect = uniq((candRole.skills_json || []).map((id) => skName.get(id)).filter(Boolean))
        const chips = uniq(await page.locator('.sk-pop .skp-chips .ro-sk').allTextContents()).map((t) => t.trim())
        const missing = expect.filter((n) => !chips.includes(n))
        check(expect.length > 0 && missing.length === 0,
          '[4] 「＋」弹层回填为该会话角色（' + candRole.name + '）的技能，缺失：' + (missing.join('、') || '无'))
        // 关闭弹层，避免影响后续步骤
        await cbPlus.first().click()
        await page.waitForSelector('.sk-pop', { state: 'detached', timeout: 2500 }).catch(() => {})
      }
    }

    // ---------- [6] 点锁定徽标 → 弹窗 → 新建会话 → 解锁 ----------
    check(await hasLockBadge(page), '[6] 前置：当前会话处于锁定态')
    const idsBefore = (await listOf()).map((s) => s.session_id)
    await page.locator('.preset-lock').click()
    await page.waitForSelector('.cd-box', { timeout: 6000 })
    const dlgText = await page.locator('.cd-box').innerText()
    check(dlgText.includes('预设已锁定'), '[6] 弹窗说明预设已锁定')
    check(dlgText.includes('模型'), '[6] 弹窗说明模型仍可切换')
    await page.locator('.cd-box button:has-text("新建会话")').first().click()
    check(await waitLockState(page, false), '[6] 新建会话后：锁定徽标消失')
    const dlgGone = await page.locator('.cd-box').waitFor({ state: 'detached', timeout: 2500 })
      .then(() => true).catch(() => false)
    check(dlgGone, '[6] 弹窗已关闭（无残留弹窗）')
    check((await titleOf(page)).trim() === '未命名创作', '[6] 新建会话后：已切到新会话（未命名创作）')
    check(!(await roleDisabled(page)), '[6] 新建会话后：角色下拉恢复可用')
    check(!(await modeDisabled(page)), '[6] 新建会话后：模式下拉恢复可用')
    check(!(await modelDisabled(page)), '[6] 新建会话后：模型下拉一直可用')
    check(await openDropdown(page, '.su-role'), '[6] 新建会话后：角色下拉可展开')
    await closeDropdowns(page)
    // 收尾统计：找出 [6]「新建会话」多出来的会话以便清理。后端偶发 socket 抖动属清理环节，
    // 不影响功能验收，故单独 try/catch，避免误判 PRESET_LOCK_FAIL。
    try {
      const idsAfter = (await listOf()).map((s) => s.session_id)
      for (const id of idsAfter) if (!idsBefore.includes(id)) created.push(id)
    } catch (e) {
      console.log('  ! 收尾 listOf 抖动（仅影响清理）：' + (e && e.message ? e.message : e))
    }

    // ---------- [7] 无 JS 报错 ----------
    const realErrs = jsErrors.filter((e) => !/favicon|ResizeObserver|Failed to load resource/i.test(e))
    check(realErrs.length === 0, '[7] 无 JS 报错' + (realErrs.length ? '：' + realErrs.slice(0, 3).join(' | ') : ''))
  } finally {
    // 清理：只删本次测试创建的会话，不碰用户数据
    for (const id of uniq(created)) {
      await page.request.delete(API + '/creative/session/' + id).catch(() => {})
    }
    // 还原「最新会话」的位置（测试为验证 [4] 把一条历史会话顶到了最前）
    if (newestBefore) {
      const s = (await listOf()).find((x) => x.session_id === newestBefore)
      if (s) await jpatch(page, '/creative/session/' + newestBefore, { mode: s.mode })
    }
    await browser.close()
  }

  console.log('\n通过 ' + pass + ' 项，失败 ' + fails.length + ' 项')
  if (fails.length) {
    console.log('PRESET_LOCK_FAIL')
    fails.forEach((f) => console.log('  - ' + f))
    process.exit(1)
  }
  console.log('PRESET_LOCK_OK')
}

main().catch((e) => {
  console.log('PRESET_LOCK_FAIL')
  console.log(e && e.stack ? e.stack : e)
  process.exit(1)
})
