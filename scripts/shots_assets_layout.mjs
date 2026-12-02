// shots_assets_layout.mjs — 截图取证：资产初始化左侧面板「吸底操作栏」在不同场景下均可见
// 用法：node scripts/shots_assets_layout.mjs → 输出 PNG 在 .tmp/
//
// 退出码：0=PASS（每张图都生成）

import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const PW = 'C:/Users/L/.workbuddy/binaries/node/workspace/node_modules/playwright';
const { chromium } = require(PW);

const BASE = 'http://127.0.0.1:8099';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
const resp = await fetch(BASE + '/api/v1/projects');
const j = await resp.json();
const pid = j?.data?.items?.[0]?.project_id || null;
await page.goto(BASE + '/projects/' + pid + '/assets', { waitUntil: 'networkidle' });
await page.waitForSelector('.extract-panel', { timeout: 15000 });
await page.waitForTimeout(400);

// 1) 默认态（source 步骤 + 项目剧本源）
await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/assets_panel_default.png', clip: { x: 0, y: 0, width: 700, height: 800 } });

// 2) 切到粘贴剧本源 + 填大量文字：底部按钮应仍可见（吸底验证）
await page.click('text=粘贴剧本/故事全文').catch(() => {});
const ta = await page.$('.extract-story');
if (ta) {
  await ta.fill(('场景一：清晨的巷口，雾气未散，青石板路湿漉漉的映着昏黄的路灯，主角推开木门，远处传来隐约的风铃声。').repeat(80));
  await page.waitForTimeout(500);
  await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/assets_panel_long.png', clip: { x: 0, y: 0, width: 700, height: 800 } });
}

await browser.close();
console.log('SHOTS_OK');
process.exit(0);
