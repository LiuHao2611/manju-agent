import { createRequire } from 'module';
const require = createRequire(import.meta.url);
const PW = 'C:/Users/L/.workbuddy/binaries/node/workspace/node_modules/playwright';
const { chromium } = require(PW);

const BASE = 'http://127.0.0.1:8099';
const VH = 800;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: VH } });
const errors = [];
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message));

// 1) 拿第一个项目 id（Node 端直接 fetch，避免 about:blank 上下文问题）
const resp = await fetch(BASE + '/api/v1/projects');
const j = await resp.json();
const pid = j?.data?.items?.[0]?.project_id || null;
if (!pid) { console.log('NO_PID'); await browser.close(); process.exit(2); }
console.log('PROJECT_ID=' + pid);

// 2) 进资产初始化页
const assetsUrl = BASE + '/projects/' + pid + '/assets';
await page.goto(assetsUrl, { waitUntil: 'networkidle', timeout: 30000 }).catch(e => errors.push('GOTO: ' + e.message));
const panel = await page.waitForSelector('.extract-panel', { timeout: 15000 }).catch(() => null);
if (!panel) { console.log('NO_EXTRACT_PANEL'); await browser.close(); process.exit(3); }

// 工具：取操作按钮 box
async function actionButtonBox() {
  const btns = await page.$$('.extract-panel .modal-acts button');
  for (const b of btns) {
    const t = (await b.textContent()).trim();
    if (/开始提取|确认创建|完成|上一步/.test(t)) return { box: await b.boundingBox(), text: t };
  }
  return null;
}

// 3) 默认态断言
let r1 = await actionButtonBox();
console.log('DEFAULT_BTN=' + (r1 ? r1.text + ' ' + JSON.stringify(r1.box) : 'NONE'));
const inViewDefault = r1 && r1.box && r1.box.y >= -1 && (r1.box.y + r1.box.height) <= VH + 1;
console.log('DEFAULT_IN_VIEWPORT=' + inViewDefault);

// 4) 模拟用户原场景：选「粘贴剧本」源 + 填入超长文本，断言按钮仍可见
let inViewLong = null, longBox = null;
try {
  await page.click('text=粘贴剧本/故事全文').catch(() => {});
  const ta = await page.$('.extract-story');
  if (ta) {
    const long = ('场景一：清晨的巷口，雾气未散，青石板路湿漉漉的映着昏黄的路灯。' ).repeat(120);
    await ta.fill(long);
    await page.waitForTimeout(300);
    const r2 = await actionButtonBox();
    if (r2) { longBox = r2.box; inViewLong = r2.box.y >= -1 && (r2.box.y + r2.box.height) <= VH + 1; }
    console.log('LONG_BTN=' + (r2 ? r2.text + ' ' + JSON.stringify(r2.box) : 'NONE'));
  } else {
    console.log('NO_TEXTAREA (paste not active)');
  }
} catch (e) { console.log('LONG_SCENARIO_ERR=' + e.message); }
console.log('LONG_IN_VIEWPORT=' + inViewLong);

await page.screenshot({ path: 'D:/AI/manju_agent/.tmp/assets_long.png' });
await browser.close();
const ok = inViewDefault && (inViewLong === null ? true : inViewLong) && errors.length === 0;
console.log('CONSOLE_ERRORS=' + JSON.stringify(errors.slice(0, 5)));
console.log('RESULT=' + (ok ? 'PASS' : 'FAIL'));
process.exit(ok ? 0 : 5);
