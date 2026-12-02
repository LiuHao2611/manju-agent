// prove-it 验收：QQ 官方机器人控制台 v3（真浏览器 + 逐步截图 + 控制台零报错）
// 守的行为：布局铺开不挤中间、无类名冲突导致的贴边、7 页签可用、硬件详尽、日志/报表/SSH、深浅主题。
// 运行：node tests/verify_qq_official_panel.mjs
import { chromium } from 'playwright';
import path from 'node:path';
import fs from 'node:fs';

const OUT = path.resolve('tests/_qq_refactor_shots');
fs.mkdirSync(OUT, { recursive: true });
const URL = 'http://127.0.0.1:8099/qq-official';
const IGNORE = [/ERR_CONNECTION_REFUSED/, /Failed to load resource/];

const browser = await chromium.launch({ headless: true });
const results = [];
function check(name, cond, detail) { results.push({ name, pass: !!cond, detail }); }

async function runScheme(scheme, tag) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: scheme });
  // 页面主题来自 localStorage.wn_settings.theme（默认 dark），colorScheme 仅在 auto 模式生效。
  // 必须显式写 localStorage 才能真实切换，否则 light 分支是假阳性。
  await ctx.addInitScript((m) => {
    try { localStorage.setItem('wn_settings', JSON.stringify({ theme: m })) } catch (e) {}
  }, scheme);
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => { if (m.type() === 'error' && !IGNORE.some(r => r.test(m.text()))) errors.push('console: ' + m.text()); });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(3000);

  const p = (n) => path.join(OUT, `${tag}-${n}.png`);

  // --- 布局：铺开不挤中间（守这次的核心反馈）---
  const qqo = await page.locator('.qqo').boundingBox();
  const main = await page.locator('.main').boundingBox();
  const ratio = qqo && main ? qqo.width / main.width : 0;
  check(`[${tag}] 内容铺满主区(>85%)`, ratio > 0.85, `ratio=${ratio.toFixed(2)} qqo=${qqo?.width} main=${main?.width}`);

  // --- 无类名冲突：信息格 padding 必须是 11px 量级（被 .mini 按钮覆盖会塌成 5px）---
  // mini-stat 位于「报表」页签（硬件页用的是 .panel-card/.kv），需在报表页断言
  await page.locator('.tab', { hasText: '报表' }).click();
  await page.waitForTimeout(600);
  const statPad = await page.locator('.mini-stat').first().evaluate(el => getComputedStyle(el).padding).catch(() => '');
  check(`[${tag}] mini-stat 内边距充足`, /1[0-9]px|1[0-9]\.?\d*px/.test(statPad) && !/^5px/.test(statPad), `padding=${statPad}`);

  // --- 硬件监控详尽性（切回硬件页）---
  await page.locator('.tab', { hasText: '硬件监控' }).click();
  await page.waitForTimeout(1200);
  check(`[${tag}] 7 页签`, (await page.locator('.tabs .tab').count()) === 7, 'tabs=' + await page.locator('.tabs .tab').count());
  check(`[${tag}] 手机已连接`, (await page.locator('.conn.ok').count()) > 0);
  const cardCount = await page.locator('.panel-card').count();
  check(`[${tag}] 硬件分区卡片>=6`, cardCount >= 6, 'cards=' + cardCount);
  const thermalRows = await page.locator('.thermal').count();
  check(`[${tag}] 温控区详尽(>=15)`, thermalRows >= 15, 'thermals=' + thermalRows);
  const coreRows = await page.locator('.core').count();
  check(`[${tag}] 每核频率(8核)`, coreRows === 8, 'cores=' + coreRows);
  const mountRows = await page.locator('.mount').count();
  check(`[${tag}] 分区挂载列示`, mountRows >= 2, 'mounts=' + mountRows);
  await page.screenshot({ path: p('hardware'), fullPage: true });

  // --- 日志 ---
  await page.locator('.tab', { hasText: '日志' }).click();
  // 等待 watch(tab) 触发的 loadLogs 真正填入内容（不再依赖固定 sleep）
  await page.waitForFunction(() => {
    const el = document.querySelector('.log-box pre');
    return el && el.textContent.length > 20;
  }, undefined, { timeout: 8000 }).catch(() => {});
  check(`[${tag}] 日志源下拉`, (await page.locator('.log-ctl select').count()) >= 2);
  const logLen = (await page.locator('.log-box pre').innerText()).length;
  check(`[${tag}] 日志有内容`, logLen > 20, 'len=' + logLen);
  await page.screenshot({ path: p('logs'), fullPage: true });

  // --- 报表 ---
  await page.locator('.tab', { hasText: '报表' }).click();
  await page.waitForTimeout(600);
  check(`[${tag}] 趋势图 4 张`, (await page.locator('.chart-grid .trend').count()) === 4, 'trends=' + await page.locator('.chart-grid .trend').count());
  await page.screenshot({ path: p('reports'), fullPage: true });

  // --- SSH 终端（含危险命令拦截）---
  await page.locator('.tab', { hasText: 'SSH' }).click();
  await page.waitForTimeout(400);
  await page.locator('.ssh-input input').fill('uptime');
  await page.locator('.ssh-input .btn-mini').click();
  await page.waitForTimeout(2500);
  const sshText = await page.locator('.ssh-box').innerText();
  check(`[${tag}] SSH 执行命令有输出`, /up \d|load average/.test(sshText), 'tail=' + sshText.slice(-120).replace(/\s+/g,' '));
  // 危险命令必须被拦
  await page.locator('.ssh-input input').fill('reboot');
  await page.locator('.ssh-input .btn-mini').click();
  await page.waitForTimeout(1500);
  const sshAfter = await page.locator('.ssh-box').innerText();
  check(`[${tag}] SSH 拦危险命令`, /黑名单|拒绝/.test(sshAfter));
  await page.screenshot({ path: p('ssh'), fullPage: true });

  // --- 总览 ---
  await page.locator('.tab', { hasText: '总览' }).click();
  await page.waitForTimeout(400);
  check(`[${tag}] 总览 4 metric`, (await page.locator('.metric').count()) === 4);
  await page.screenshot({ path: p('overview'), fullPage: true });

  // --- 主题：html 必须真的挂上对应 dark/light 类，正文色随主题改变 ---
  const theme = await page.evaluate(() => ({
    htmlClass: document.documentElement.className,
    isDark: document.documentElement.classList.contains('dark'),
    isLight: document.documentElement.classList.contains('light'),
    color: getComputedStyle(document.querySelector('.qqo')).color,
    bg: getComputedStyle(document.body).backgroundColor,
  }));
  const themeOk = scheme === 'dark' ? theme.isDark && !theme.isLight : theme.isLight && !theme.isDark;
  check(`[${tag}] 主题类真实切换为 ${scheme}`, themeOk, JSON.stringify(theme));
  // dark 正文浅色(#eef0f5→rgb(238,240,245)) / light 正文深色(#1d2129→rgb(29,33,41))
  const wantColor = scheme === 'dark' ? 'rgb(238, 240, 245)' : 'rgb(29, 33, 41)';
  check(`[${tag}] 正文色随主题(${scheme})`, theme.color === wantColor, `color=${theme.color} want=${wantColor}`);

  check(`[${tag}] 控制台零页面级报错`, errors.length === 0, errors.join(' | ') || 'none');
  await ctx.close();
}

await runScheme('dark', 'dark');
await runScheme('light', 'light');

console.log(JSON.stringify({ results, failed: results.filter(r => !r.pass).length }, null, 2));
await browser.close();
process.exit(results.some(r => !r.pass) ? 1 : 0);
