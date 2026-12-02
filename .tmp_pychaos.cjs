const { chromium } = require('playwright');
const path = require('path');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();

  // Intercept network requests to find the upload/result API
  page.on('request', req => {
    console.log('REQUEST:', req.method(), req.url());
  });
  page.on('response', res => {
    console.log('RESPONSE:', res.status(), res.url());
  });

  await page.goto('https://pychaos.io/');
  await page.waitForLoadState('networkidle');

  const fileInput = await page.locator('input[type="file"]');
  await fileInput.setInputFiles('D:\\AI\\manju_agent\\server\\_vendor\\routers_compiled.cpython-313.pyc');

  await page.locator('button:has-text("Upload File")').click();

  // Wait for result
  await page.waitForTimeout(60000);

  const html = await page.content();
  console.log('PAGE HTML:', html.substring(0, 2000));

  await browser.close();
})();
