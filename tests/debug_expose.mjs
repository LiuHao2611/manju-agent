import { chromium } from 'playwright'
const b = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-webgl'] })
const p = await (await b.newContext({ viewport: { width: 1440, height: 900 } })).newPage()
const errs = []
p.on('pageerror', e => errs.push('' + e.message))
p.on('console', m => { if (m.type() === 'error') errs.push(m.text()) })
await p.goto('http://127.0.0.1:8099/creative', { waitUntil: 'networkidle' })
await p.locator('.tab', { hasText: '词典浏览' }).first().click()
await p.waitForTimeout(2000)
const r = await p.evaluate(() => {
  const c = document.querySelector('.galaxy-canvas')
  const out = { hasCanvas: !!c }
  if (c) {
    const inst = c.__vueParentComponent
    out.instExists = !!inst
    out.exposedKeys = inst && inst.exposed ? Object.keys(inst.exposed) : 'NO_EXPOSED'
    out.proxyKeys = inst && inst.proxy ? Object.keys(inst.proxy).filter(k => typeof inst.proxy[k] === 'function' || k.startsWith('galaxy') || k.startsWith('camera') || k === 'planetCount').slice(0, 20) : 'NO_PROXY'
  }
  return out
})
console.log(JSON.stringify(r, null, 2))
console.log('ERRS', JSON.stringify(errs.slice(0, 3)))
await b.close()