/**
 * 复现"放大图片后左上角残留"BUG + DOM 探测
 * 流程：插入历史 → 打开 /txt2img → 切历史 tab → 点放大 → 关闭 → 检查 DOM 残留
 */
import { chromium } from 'playwright'
import { execSync } from 'child_process'

const DB_HELPER = 'tests\\_db_insert_history.py.to-delete'
const run = (cmd) => execSync(`python ${DB_HELPER} ${cmd}`, { encoding: 'utf8' }).trim()

// 1. 确保有测试数据
run('insert')

const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } })

async function gotoTxt2Img() {
  await page.goto('http://127.0.0.1:8099/txt2img', { waitUntil: 'domcontentloaded', timeout: 60000 })
  try { await page.waitForSelector('.t2i', { timeout: 15000 }) } catch {}
  await page.waitForTimeout(2000)
}

await gotoTxt2Img()

// 2. 切到历史 tab
console.log('--- 切到历史 tab ---')
const histTabBtn = page.locator('.res-tabs span:has-text("历史记录")').first()
await histTabBtn.click()
await page.waitForTimeout(2000)

// 4. 等历史数据出现
const histImg = page.locator('.asset-grid img').first()
const histImgVisible = await histImg.count() > 0 && await histImg.isVisible()
console.log('历史数据加载:', histImgVisible)
if (!histImgVisible) {
  console.log('❌ 无历史数据，请检查 DB 插入')
  await page.screenshot({ path: 'tests\\_shot_no_history.png' })
  await browser.close()
  process.exit(1)
}

// 5. 点"放大"按钮（ph-acts 内的 ghost button）
console.log('--- 点击放大按钮 ---')
const zoomBtn = page.locator('.asset-card .ph-acts button:has-text("放大")').first()
await zoomBtn.click()
await page.waitForTimeout(1500)

// 6. 截图（弹窗打开状态）
await page.screenshot({ path: 'tests\\_shot_preview_open.png', fullPage: false })

// 7. 关闭弹窗（点 ×）
console.log('--- 关闭弹窗 ---')
const closeBtn = page.locator('.el-dialog .el-dialog__headerbtn').first()
if (await closeBtn.count() > 0) {
  await closeBtn.click()
} else {
  // 按 Esc
  await page.keyboard.press('Escape')
}
await page.waitForTimeout(1500)

// 8. 截图（弹窗关闭后）
await page.screenshot({ path: 'tests\\_shot_preview_closed.png', fullPage: false })

// 9. DOM 探测：检查 body 内顶层 div + 任何 fixed 定位的图片
console.log('--- DOM 探测：body 末尾残留节点 ---')
const bodyTail = await page.evaluate(() => {
  const body = document.body
  const children = Array.from(body.children)
  const tail = children.slice(-10)
  return tail.map((el) => ({
    tag: el.tagName,
    cls: el.className && (typeof el.className === 'string' ? el.className.slice(0, 80) : '[svg]'),
    id: el.id,
    style: el.getAttribute('style') ? el.getAttribute('style').slice(0, 80) : '',
    pos: getComputedStyle(el).position,
    z: getComputedStyle(el).zIndex,
  }))
})
console.log(JSON.stringify(bodyTail, null, 2))

console.log('--- 全屏 fixed 元素列表 ---')
const fixedEls = await page.evaluate(() => {
  const all = document.querySelectorAll('*')
  const list = []
  all.forEach((el) => {
    const cs = getComputedStyle(el)
    if ((cs.position === 'fixed' || cs.position === 'absolute') &&
        (cs.zIndex && cs.zIndex !== 'auto') &&
        (parseInt(cs.zIndex) > 100 || el.tagName === 'IMG' || el.className.includes('el-overlay') || el.className.includes('el-dialog'))) {
      const rect = el.getBoundingClientRect()
      list.push({
        tag: el.tagName,
        cls: (typeof el.className === 'string' ? el.className.slice(0, 100) : '[svg]'),
        pos: cs.position,
        z: cs.zIndex,
        top: rect.top, left: rect.left, w: rect.width, h: rect.height,
        vis: cs.visibility, opa: cs.opacity,
      })
    }
  })
  return list.slice(0, 30)
})
console.log(JSON.stringify(fixedEls, null, 2))

console.log('--- 所有 <img> 元素位置 ---')
const imgs = await page.evaluate(() => {
  const list = []
  document.querySelectorAll('img').forEach((el) => {
    const cs = getComputedStyle(el)
    const rect = el.getBoundingClientRect()
    list.push({
      src: (el.src || '').slice(0, 60),
      cls: (typeof el.className === 'string' ? el.className.slice(0, 60) : '[svg]'),
      pos: cs.position,
      top: rect.top, left: rect.left, w: rect.width, h: rect.height,
      opa: cs.opacity, vis: cs.visibility,
    })
  })
  return list.filter(x => x.top < 100 && x.left < 100 && x.w > 10 && x.h > 10)
})
console.log('可疑左上角 <img>：')
console.log(JSON.stringify(imgs, null, 2))

// 10. 清理（DB helper 里 insert/delete 是同一个脚本，delete 时参数 'delete' 即幂等删除测试任务）
run('delete')

await browser.close()
console.log('--- DONE ---')