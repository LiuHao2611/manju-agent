/**
 * 验收：浮窗拾色器（Coloris）必须跟随预览里的编辑框，不许跳到页面左上角。
 *
 * 回归背景（2026-09-14）：
 *  点预览区域 → 浮窗 → 点色块 → 拾色器弹到 (0, margin=2)。
 *  根因：openColorisFor 用临时 input 当锚点，但 ① 重新 Coloris({el: tmp}) 覆盖全局绑定；
 *  ② blur 即删锚点（Coloris focusInput 打开瞬间抢焦点 → 锚点 rect 全 0 → 弹层跳左上角）。
 *
 * 运行：cd D:\AI\manju_agent && node tests/verify_coloris_anchor.mjs
 * 退出码 0=通过。
 */
import { chromium } from 'playwright';

const URL = 'http://127.0.0.1:8080/pic/theme-editor';
const checks = [];
const ok = (name, cond, extra = '') => {
  checks.push({ name, pass: !!cond });
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? '  — ' + extra : ''}`);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const pg = await ctx.newPage();
const errs = [];
pg.on('pageerror', e => errs.push(String(e)));

try {
  await pg.goto(URL, { waitUntil: 'networkidle', timeout: 60000 });
  await pg.waitForSelector('#pvTabs button', { timeout: 30000 });

  // 点预览图上的颜色热区 → 浮窗
  const target = await pg.evaluate(() => {
    const els = [...document.querySelectorAll('.pv-region')];
    const e = els.find(x => ['card', 'bg', 'accent', 'track', 'fill_start'].includes(x.dataset.field)) || els[0];
    const r = e.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2, f: e.dataset.field };
  });
  await pg.mouse.click(target.x, target.y);
  await pg.waitForTimeout(500);
  ok('点击预览热区后浮窗出现', await pg.$eval('#pop', e => !e.hidden));

  // 点浮窗里的色块 → 拾色器必须出现在色块旁
  const sw = await pg.$('#pop .swatch');
  ok('浮窗里有色块', !!sw);
  const sb = await sw.boundingBox();
  await sw.click();
  await pg.waitForTimeout(600);

  const st = await pg.evaluate(() => {
    const p = document.querySelector('.clr-picker');
    const r = p ? p.getBoundingClientRect().toJSON() : null;
    return {
      open: p ? getComputedStyle(p).visibility !== 'hidden' && p.offsetParent !== null : false,
      rect: r,
      anchorAlive: !!document.querySelector('.clr-trigger'),
    };
  });
  ok('拾色器弹层打开', st.open, st.rect ? `at ${Math.round(st.rect.x)},${Math.round(st.rect.y)}` : '');
  ok('临时锚点存活（不被 blur 自毁）', st.anchorAlive);
  if (st.rect) {
    const dx = Math.abs(st.rect.x - sb.x), dy = Math.abs(st.rect.y - sb.y);
    ok('弹层跟随浮窗色块（非左上角）',
      st.rect.x > 10 && st.rect.y > 10 && dx < 120 && dy < 80,
      `弹层(${Math.round(st.rect.x)},${Math.round(st.rect.y)}) vs 色块(${Math.round(sb.x)},${Math.round(sb.y)})`);
  }

  // 右侧面板颜色输入框的拾色器仍正常（回归保护）
  await pg.keyboard.press('Escape');
  await pg.waitForTimeout(300);
  const inp = await pg.$('.crow .clr[data-key="card"]');
  const ib = await inp.boundingBox();
  await pg.mouse.click(ib.x + ib.width / 2, ib.y + ib.height / 2);
  await pg.waitForTimeout(600);
  const st2 = await pg.evaluate(() => {
    const p = document.querySelector('.clr-picker');
    const r = p ? p.getBoundingClientRect().toJSON() : null;
    return { open: p && p.offsetParent !== null, rect: r };
  });
  ok('右侧输入框拾色器仍跟随输入框',
    st2.open && st2.rect && Math.abs(st2.rect.x - ib.x) < 120 && st2.rect.x > 10,
    `弹层(${Math.round(st2.rect.x)},${Math.round(st2.rect.y)}) vs 输入框(${Math.round(ib.x)},${Math.round(ib.y)})`);

  // 点浮窗外区域关闭 → 拾色器应同步关闭（点外部天然被 Coloris 委托接收）
  await pg.mouse.click(700, 900);
  await pg.waitForTimeout(400);
  const st3 = await pg.evaluate(() => {
    const p = document.querySelector('.clr-picker');
    return { closed: !p || p.offsetParent === null || getComputedStyle(p).visibility === 'hidden' };
  });
  ok('点击外部后拾色器同步关闭', st3.closed);

  ok('全程无 JS 报错（无栈溢出递归）', errs.length === 0, errs.slice(0, 2).join(' | '));
} catch (e) {
  ok('脚本未抛异常', false, String(e).slice(0, 300));
} finally {
  await browser.close();
}

const failed = checks.filter(c => !c.pass);
console.log(`\n${checks.length - failed.length}/${checks.length} 通过`);
if (failed.length) { console.log('FAILED: ' + failed.map(f => f.name).join(', ')); process.exit(1); }
console.log('COLORIS_ANCHOR_OK');
