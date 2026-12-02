// SVG -> PNG 批量光栅化（Playwright/Chromium 渲染，输出透明背景 PNG）
// 用法: node svg2png.js <svgPath> <outPng> <scale>
// 输出: JSON {w, h, alpha:true}
const { chromium } = require('playwright');

(async () => {
  const [svgPath, outPath, scaleArg] = process.argv.slice(2);
  const scale = parseInt(scaleArg || '2', 10);
  const fileUrl = 'file:///' + svgPath.replace(/\\/g, '/');
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1024, height: 1024 } });
    await page.goto(fileUrl);
    await page.waitForTimeout(150);
    const el = page.locator('svg').first();
    const box = await el.boundingBox();
    if (!box) { console.log(JSON.stringify({ error: 'no svg box' })); process.exit(1); }
    const w = Math.max(2, Math.ceil(box.width));
    const h = Math.max(2, Math.ceil(box.height));
    await page.setViewportSize({ width: Math.ceil(box.x + box.width) + 2, height: Math.ceil(box.y + box.height) + 2 });
    await page.waitForTimeout(100);
    const box2 = await el.boundingBox();
    await page.screenshot({
      path: outPath,
      omitBackground: true,
      clip: { x: Math.max(0, box2.x), y: Math.max(0, box2.y), width: w, height: h }
    });
    console.log(JSON.stringify({ w, h, alpha: true }));
  } finally {
    await browser.close();
  }
})().catch(e => { console.log(JSON.stringify({ error: String(e).slice(0, 300) })); process.exit(1); });
