const { chromium } = require('playwright');
const fs = require('fs');

const uuid = '44c11cd6-9ff0-4765-adec-1e17ca6066cb';
const resultUrl = `https://pychaos.io/decompiled?uuid=${uuid}`;

(async () => {
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext();
  const page = await context.newPage();

  // Poll the result page every 10 seconds for up to 5 minutes
  for (let i = 0; i < 30; i++) {
    await page.goto(resultUrl);
    await page.waitForLoadState('networkidle');
    const html = await page.content();
    if (!html.includes('Pyc file in queue')) {
      console.log('RESULT HTML:', html.substring(0, 5000));
      fs.writeFileSync('D:\\AI\\manju_agent\\.tmp_pychaos_result.html', html);
      break;
    }
    console.log(`Attempt ${i + 1}: still in queue`);
    await page.waitForTimeout(10000);
  }

  await browser.close();
})();
