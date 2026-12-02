// prove-it 验收：QQ 官方机器人生产控制台顶部「手机状态栏」（单行 / 无气泡 / 真实数据）
// 运行：node tests/_qq_refactor_shots/verify_hw_header.mjs
import { chromium } from 'playwright';
import path from 'node:path';
import fs from 'node:fs';

const OUT = path.resolve('tests/_qq_refactor_shots');
fs.mkdirSync(OUT, { recursive: true });
const URL = 'http://127.0.0.1:8099/qq-official';
const results = [];
function check(name, cond, detail) { results.push({ name, pass: !!cond, detail }); }

const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
const errors = [];
page.on('console', m => {
  if (m.type() === 'error' && !/favicon|404|logo\.png/i.test(m.text())) errors.push('console: ' + m.text().slice(0, 200));
});
page.on('pageerror', e => errors.push('pageerror: ' + e.message));

let phoneStatus = null;
page.on('response', r => {
  if (r.url().includes('/api/phone/status')) r.json().then(d => { phoneStatus = d; }).catch(() => {});
});

await page.goto(URL, { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(12000); // 等两轮 5s 轮询以差分出网速

// 外壳标题
check('[外壳] 标题', (await page.locator('.cb-left b').innerText()).includes('QQ 官方机器人'));

// 顶部栏必须只占一行：console-bar 高度不能是两行那样（<60px）
const barBox = await page.locator('.console-bar').boundingBox();
check('[布局] 顶部栏单行', barBox && barBox.height < 56, `barHeight=${barBox && barBox.height}`);

// 状态栏用 .sb，气泡 .cb-hw 必须已移除
check('[布局] 无旧气泡 cb-hw', (await page.locator('.cb-hw').count()) === 0);
check('[布局] 状态栏存在', (await page.locator('.sb').count()) >= 1);
// 无气泡：.sb 不应有可见边框/背景
const sbStyle = await page.locator('.sb').first().evaluate(el => {
  const s = getComputedStyle(el);
  return { border: s.borderTopWidth, bg: s.backgroundColor, radius: s.borderTopLeftRadius };
});
check('[样式] 无气泡边框', sbStyle.border === '0px', JSON.stringify(sbStyle));
check('[样式] 无气泡背景', /rgba\(0, 0, 0, 0\)|transparent/.test(sbStyle.bg), JSON.stringify(sbStyle));

const sbText = await page.locator('.sb').first().innerText();
check('[状态栏] 网速', /↓/.test(sbText) && /KB\/s|MB\/s/.test(sbText), sbText);
check('[状态栏] 电量字段', sbText.includes('电'), sbText);
check('[状态栏] 本地时间', /\d{2}:\d{2}:\d{2}/.test(sbText), sbText);
check('[状态栏] 时区', sbText.includes('Asia/Shanghai'), sbText);
check('[状态栏] 温度/CPU/内存/运行', sbText.includes('温') && sbText.includes('CPU') && sbText.includes('内存') && sbText.includes('运行'), sbText);
// 真机电池节点未暴露：电量显示 —，不编数字
check('[状态栏] 电池不编数字', !/电\s*\d+%/.test(sbText), sbText);
check('[API] phone/status ok', phoneStatus && phoneStatus.ok === true,
  phoneStatus ? `ok=${phoneStatus.ok}` : 'no response');
check('[状态栏] 真实时区', !!phoneStatus && phoneStatus.timezone === 'Asia/Shanghai');

await page.screenshot({ path: path.join(OUT, 'hw-header.png'), fullPage: false });
await browser.close();

const pass = results.filter(r => r.pass).length;
console.log(JSON.stringify({ pass, total: results.length, sbText, errors, results }, null, 2));
for (const r of results) if (!r.pass) console.error('FAIL:', r.name, r.detail);
if (errors.length) console.error('CONSOLE ERRORS:', errors);
process.exit(pass === results.length && errors.length === 0 ? 0 : 1);
