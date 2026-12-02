/** 检查输入区附近的按钮（发送按钮）结构，便于稳定触发发送。 */
const { chromium } = require('D:/AI/manju_agent/node_modules/playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.goto('http://127.0.0.1:8900/', { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(6000);

  const editors = await page.$$('[contenteditable="true"]');
  let target = null;
  for (const el of editors) {
    const box = await el.boundingBox();
    if (box && box.width > 200) { target = el; break; }
  }
  if (!target) { console.log('NO_COMPOSER'); await browser.close(); return; }
  await target.click();
  await page.keyboard.insertText('测试输入');
  await page.waitForTimeout(600);

  const info = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll('button').forEach(b => {
      const r = b.getBoundingClientRect();
      if (r.bottom > 400) {
        out.push({
          label: b.getAttribute('aria-label') || '',
          title: b.getAttribute('title') || '',
          cls: (b.className || '').toString().slice(0, 80),
          text: (b.innerText || '').trim().slice(0, 20),
          disabled: b.disabled,
          rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
        });
      }
    });
    return out;
  });
  console.log(JSON.stringify(info, null, 1));
  await browser.close();
})();
