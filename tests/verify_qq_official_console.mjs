// prove-it 验收：QQ 官方机器人生产控制台（复用 SnowLuma WebUI + 本地适配层）
// 入口 /qq-official → iframe 加载 127.0.0.1:8097；验证 iframe 内控制台真实渲染、品牌文案、双主题、零报错。
// 运行：node tests/verify_qq_official_console.mjs
import { chromium } from 'playwright';
import path from 'node:path';
import fs from 'node:fs';

const OUT = path.resolve('tests/_qq_refactor_shots');
fs.mkdirSync(OUT, { recursive: true });
const URL = 'http://127.0.0.1:8099/qq-official';
const results = [];
function check(name, cond, detail) { results.push({ name, pass: !!cond, detail }); }

const browser = await chromium.launch({ headless: true });

async function runScheme(scheme, tag) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: scheme });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => {
    if (m.type() === 'error' && !/favicon|404|logo\.png/i.test(m.text())) errors.push('console: ' + m.text().slice(0, 200));
  });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));

  // 8097 首页会自动注入 token 跳过登录页（本地单人工具）
  await page.goto(URL, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2500);

  // 外壳
  check(`[${tag}] 外壳标题`, (await page.locator('.cb-left b').innerText()).includes('QQ 官方机器人'));
  check(`[${tag}] 有旧版回退入口`, (await page.locator('.cb-link', { hasText: '旧版' }).count()) === 1);

  // iframe 出现并加载
  const frame = page.frameLocator('.console-frame');
  await page.waitForTimeout(3500);

  // 控制台侧边栏（在 iframe 内）
  const navText = await frame.locator('body').innerText().catch(() => '');
  check(`[${tag}] 控制台已渲染`, navText.length > 200, `bodylen=${navText.length}`);
  check(`[${tag}] 导航项:总览`, navText.includes('总览'));
  check(`[${tag}] 导航项:日志`, navText.includes('日志'));
  check(`[${tag}] 真实数据:主机名sagit`, /sagit/i.test(navText));
  check(`[${tag}] 真实数据:在线账号`, navText.includes('在线账号'));
  check(`[${tag}] 真实数据:CPU`, navText.includes('CPU'));

  // 品牌改造：不应再看到用户可见的 "SnowLuma 控制台 / WebUI"
  check(`[${tag}] 无旧品牌展示`, !/SnowLuma 控制台|SnowLuma WebUI|© \d{4} SnowLuma/.test(navText), navText.slice(0, 120).replace(/\n/g, ' '));
  const title = await frame.locator('title').textContent().catch(() => '');
  check(`[${tag}] 页面标题已改`, /QQ 官方机器人/.test(title || ''), 'title=' + title);

  await page.screenshot({ path: path.join(OUT, `console-iframe-${tag}.png`), fullPage: true });

  // ---- 日志页：必须显示手机真实日志（曾经 bug 是 "0/1 条"，即前端把缺 level 的条目全过滤掉）----
  await frame.locator('a[href="/logs"]').first().click().catch(() => {});
  await page.waitForTimeout(5000);
  const logsText = await frame.locator('body').innerText().catch(() => '');
  const cnt = logsText.match(/(\d+)\/(\d+)\s*条/);
  const shown = cnt ? Number(cnt[1]) : -1;
  const total = cnt ? Number(cnt[2]) : -1;
  check(`[${tag}] 日志计数器存在`, !!cnt, cnt ? cnt[0] : '未找到 N/M 条');
  check(`[${tag}] 日志非 0/1 条`, !(shown === 0 && total === 1), cnt ? cnt[0] : '');
  check(`[${tag}] 日志条数 > 50`, shown > 50 && total > 50, `shown=${shown} total=${total}`);
  check(`[${tag}] 日志无加载失败`, !/加载日志失败|未知日志源/.test(logsText));
  check(`[${tag}] 日志级别着色生效`, /INFO/.test(logsText) && /WARN/.test(logsText));
  check(`[${tag}] 日志含真实手机内容`, /qq_bridge|nonebot|uvicorn|ALIVE/.test(logsText));
  check(`[${tag}] 日志模块列有来源`, /\[(qq_bridge|nonebot|uvicorn|conn)\]/.test(logsText));
  check(`[${tag}] 日志页无该行报错`, !/加载日志失败/.test(errors.join(' ')));
  await page.screenshot({ path: path.join(OUT, `console-logs-${tag}.png`), fullPage: true });

  check(`[${tag}] 零页面级报错`, errors.length === 0, errors.join(' | ') || 'none');
  await ctx.close();
}

await runScheme('dark', 'dark');
await runScheme('light', 'light');

console.log(JSON.stringify({ results, failed: results.filter(r => !r.pass).length }, null, 2));
await browser.close();
process.exit(results.some(r => !r.pass) ? 1 : 0);
