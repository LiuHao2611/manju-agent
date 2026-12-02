/**
 * 验收：预览缩放/平移（滚轮缩放 + 拖拽平移 + 适应/1:1），菜单长图可放大后点细节编辑。
 *
 * 运行：cd D:\AI\manju_agent && node tests/verify_preview_zoom.mjs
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

const state = () => pg.evaluate(() => {
  const img = document.querySelector('#preview');
  const r = img.getBoundingClientRect().toJSON();
  return { transform: img.style.transform, rect: r, zval: document.querySelector('#zVal').textContent };
});

try {
  await pg.goto(URL, { waitUntil: 'networkidle', timeout: 60000 });
  await pg.waitForSelector('#pvTabs button', { timeout: 30000 });

  // 切到「菜单」模板（长图，fit 后最小、最需要缩放）
  await pg.locator('#pvTabs button', { hasText: '菜单' }).click();
  await pg.waitForTimeout(1500);

  // 1) 视口变大
  const sh = await pg.$eval('#stage', e => e.getBoundingClientRect().height);
  ok('预览视口高度加大（>480px）', sh > 480, `height=${Math.round(sh)}`);

  const s0 = await state();
  ok('初始为适应状态（无缩放位移）', s0.transform === '' || s0.transform.includes('scale(1)'), s0.transform || '(none)');

  // 2) 滚轮放大（鼠标悬停在预览图中心）
  const box = await pg.$eval('#stage', e => { const r = e.getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; });
  await pg.mouse.move(box.x, box.y);
  for (let i = 0; i < 3; i++) { await pg.mouse.wheel(0, -240); await pg.waitForTimeout(120); }
  await pg.waitForTimeout(400);
  const s1 = await state();
  ok('滚轮放大生效', /scale\((?!1\))/.test(s1.transform) && s1.zval !== '100%', `transform=${s1.transform} zval=${s1.zval}`);
  ok('缩放百分比显示更新', /%$/.test(s1.zval), s1.zval);
  ok('热区跟随放大（region 尺寸变大）', await pg.evaluate(() => {
    const els = [...document.querySelectorAll('.pv-region')];
    return els.length > 0 && els.some(e => e.getBoundingClientRect().width > 60);
  }));

  // 3) 拖拽平移
  const before = (await state()).rect;
  await pg.mouse.move(box.x, box.y);
  await pg.mouse.down();
  await pg.mouse.move(box.x + 140, box.y + 60, { steps: 8 });
  await pg.mouse.up();
  await pg.waitForTimeout(300);
  const after = (await state()).rect;
  ok('拖拽平移生效', Math.abs(after.x - before.x) > 60 || Math.abs(after.y - before.y) > 40,
    `dx=${Math.round(after.x - before.x)} dy=${Math.round(after.y - before.y)}`);

  // 4) 放大状态下点击热区 → 浮窗仍能打开且贴着热区（命中跟随缩放）
  const hit = await pg.evaluate(() => {
    const el = [...document.querySelectorAll('.pv-region')].find(e => {
      const r = e.getBoundingClientRect();
      return r.width > 40 && r.height > 40 && r.x > 60 && r.y > 60;
    });
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2, rx: r.x, ry: r.y };
  });
  ok('放大后有可点击热区', !!hit);
  if (hit) {
    await pg.mouse.click(hit.x, hit.y);
    await pg.waitForTimeout(500);
    const pop = await pg.evaluate(() => {
      const p = document.querySelector('#pop');
      return { open: !p.hidden, r: p.getBoundingClientRect().toJSON() };
    });
    ok('放大后点热区浮窗打开', pop.open);
    ok('浮窗贴着热区（跟随缩放定位）',
      pop.open && Math.abs(pop.r.x - hit.rx) < 500 && Math.abs(pop.r.y - hit.ry) < 500,
      `pop(${Math.round(pop.r.x)},${Math.round(pop.r.y)}) vs region(${Math.round(hit.rx)},${Math.round(hit.ry)})`);
    await pg.keyboard.press('Escape');
    await pg.waitForTimeout(300);
  }

  // 5) 拖拽后不误触浮窗（点击抑制）
  const popBefore = await pg.$eval('#pop', e => e.hidden);
  await pg.mouse.move(box.x, box.y);
  await pg.mouse.down();
  await pg.mouse.move(box.x - 120, box.y - 50, { steps: 8 });
  await pg.mouse.up();
  await pg.waitForTimeout(300);
  const popAfter = await pg.$eval('#pop', e => e.hidden);
  ok('拖拽平移不误开/不误关浮窗', popBefore === popAfter);

  // 6) 适应按钮复位
  await pg.click('#zFit');
  await pg.waitForTimeout(300);
  const s2 = await state();
  ok('「适应」复位（z=1, 无位移）',
    s2.transform === '' || /translate\(0px, 0px\) scale\(1\)/.test(s2.transform), s2.transform || '(empty)');

  // 7) 1:1 按钮
  await pg.click('#z100');
  await pg.waitForTimeout(300);
  const s3 = await state();
  ok('「1:1」接近原图像素（90%~110%）', /^9\d%$|^100%$|^10\d%$/.test(s3.zval), s3.zval);

  // 7.5) 调颜色（同尺寸重渲染）→ 缩放/平移必须保留（2026-09-15 BUG 回归）
  // 用「菜单」长图：fit 后远小于原图，1:1 必然 scale>1，才能区分「保留缩放」与「被重置」
  await pg.click('#zFit');
  await pg.waitForTimeout(300);
  await pg.locator('#pvTabs button', { hasText: '菜单' }).click();
  await pg.waitForTimeout(1500);
  await pg.click('#z100');
  await pg.waitForTimeout(300);
  const tBefore = await pg.$eval('#preview', e => e.style.transform);
  // 通过右侧颜色输入框改色 → 触发 schedulePreview → refreshPreview（同尺寸）
  await pg.evaluate(() => setColor('accent', '#FF8800'));
  await pg.waitForTimeout(1400);   // 260ms 防抖 + 请求 + 渲染
  const tAfter = await pg.$eval('#preview', e => e.style.transform);
  ok('调颜色后缩放保留（不被重置）',
    /scale\((?!1\))/.test(tAfter) && tBefore === tAfter && tBefore !== '',
    `before=${tBefore} after=${tAfter}`);

  // 8) 换模板刷新 → 缩放重置
  await pg.locator('#pvTabs button', { hasText: '文本卡' }).click();
  await pg.waitForTimeout(1500);
  const s4 = await state();
  ok('换模板后缩放自动重置', s4.transform === '' || /scale\(1\)/.test(s4.transform), s4.transform || '(empty)');

  ok('全程无 JS 报错', errs.length === 0, errs.slice(0, 2).join(' | '));
  await pg.screenshot({ path: '../qq_bridge/tests/_shot_preview_zoom.png' });
} catch (e) {
  ok('脚本未抛异常', false, String(e).slice(0, 300));
} finally {
  await browser.close();
}

const failed = checks.filter(c => !c.pass);
console.log(`\n${checks.length - failed.length}/${checks.length} 通过`);
if (failed.length) { console.log('FAILED: ' + failed.map(f => f.name).join(', ')); process.exit(1); }
console.log('PREVIEW_ZOOM_OK');
