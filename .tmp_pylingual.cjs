const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();

  page.on('request', req => console.log('REQ:', req.method(), req.url()));
  page.on('response', res => console.log('RES:', res.status(), res.url()));

  await page.goto('https://pylingual.io/');
  await page.waitForLoadState('networkidle');

  // Try to find file input
  const fileInput = await page.locator('input[type="file"]');
  const count = await fileInput.count();
  console.log('File input count:', count);
  if (count === 0) {
    console.log('No file input found');
    console.log(await page.content());
    await browser.close();
    return;
  }

  await fileInput.setInputFiles('D:\\AI\\manju_agent\\server\\_vendor\\routers_compiled.cpython-313.pyc');

  // Click upload/decompile button
  const buttons = await page.locator('button').all();
  for (const btn of buttons) {
    const text = await btn.textContent().catch(() => '');
    console.log('Button:', text);
    if (text.toLowerCase().includes('upload') || text.toLowerCase().includes('decompile')) {
      await btn.click();
      break;
    }
  }

  // Wait for result
  await page.waitForTimeout(120000);
  const html = await page.content();
  fs.writeFileSync('D:\\AI\\manju_agent\\.tmp_pylingual_result.html', html);
  console.log('Saved result html, length:', html.length);

  await browser.close();
})();
