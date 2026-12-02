// 文生图进度条布局改造验收（不挤占布局方案）：
// 折叠态内联于标题行、展开态为绝对定位浮层；生图前后 .page-head/.ws-grid 文档流位置不变。
// 机器判定（非零退出）：断言全部通过才 exit 0。
import fs from 'fs';
import { launchChromium } from './launch_chromium_safe.mjs';

const BASE = 'http://localhost:8099';
const REC = 'D:/AI/manju_agent/tests/recordings';
const TASK_ID = 'mock-progress-1';

fs.mkdirSync(REC, { recursive: true });

const fails = [];
function assert(cond, msg) {
  if (cond) console.log('  ok  ' + msg);
  else { fails.push(msg); console.log('  FAIL ' + msg); }
}

// 布局测量：offsetTop/offsetHeight 为文档流坐标，不受页面滚动影响
async function readLayout(page) {
  return page.evaluate(() => {
    const head = document.querySelector('.page-head');
    const grid = document.querySelector('.ws-grid');
    return { headH: head.offsetHeight, gridTop: grid.offsetTop };
  });
}

// 滚动容器回顶（.page 为 overflow:auto），确保 header 与折叠态在视口内
async function scrollTop(page) {
  await page.evaluate(() => {
    const scroller = document.querySelector('.page');
    if (scroller) scroller.scrollTop = 0;
  });
  await page.waitForTimeout(100);
}

async function main() {
  const session = await launchChromium({ label: 't2i-progress' });
  try {
    const page = await session.ctx.newPage();
    await page.setViewportSize({ width: 1440, height: 900 });
    page.on('pageerror', (e) => fails.push('pageerror: ' + e.message));

    // 拦截生图 API：稳定 mock 出「进行中(running)」状态，不依赖真实 ComfyUI
    await page.route('**/api/v1/t2i/generate', (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ code: 0, data: { task_id: TASK_ID }, message: 'ok' }),
      });
    });
    await page.route(`**/api/v1/t2i/tasks/${TASK_ID}`, (route) => {
      if (route.request().method() !== 'GET') return route.continue();
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          data: {
            task: {
              task_id: TASK_ID,
              status: 'running',
              progress: 1,
              params: { count: 4 },
              progress_detail: {
                stage: 'generating', node: 'KSampler', percent: 45,
                model: 'v1-5-pruned-emaonly', sampler: 'euler', scheduler: 'normal',
                image_index: 1, image_total: 4,
                nodes: ['Checkpoint', 'ClipText', 'KSampler', 'VAEDecode', 'SaveImage'],
                node_index: 2, node_total: 5, done_count: 2,
              },
            },
          },
          message: 'ok',
        }),
      });
    });

    await page.goto(`${BASE}/txt2img`, { waitUntil: 'networkidle' });
    await page.waitForSelector('.page-head', { state: 'visible', timeout: 10000 });
    await page.waitForSelector('.ws-grid', { state: 'visible', timeout: 10000 });

    // 1) 基线：未生图时不渲染进度条
    const noProgress = await page.evaluate(() => !document.querySelector('.gen-progress'));
    assert(noProgress, '[基线] 未生图时不渲染进度条 .gen-progress');

    const base = await readLayout(page);
    console.log(`  ..  基线 .page-head 高度 = ${base.headH}px, .ws-grid offsetTop = ${base.gridTop}px`);

    // 2) 填提示词 + 触发生图
    await page.fill('textarea[placeholder*="描述你想要的画面"]', '一只赛博朋克风格的猫');
    await page.click('.generate-btn');

    // 3) 等待折叠态出现，并等首轮轮询（2500ms）返回 mock 节点
    await page.waitForSelector('.gp-collapsed', { state: 'visible', timeout: 10000 });
    await page.waitForFunction(
      () => (document.querySelector('.gp-node')?.textContent || '').includes('KSampler'),
      { timeout: 10000 },
    );

    // 4) 折叠态同行断言
    const inTabsRow = await page.evaluate(() => !!document.querySelector('.ph-tabs-row .gp-collapsed'));
    assert(inTabsRow, '[折叠态] .gp-collapsed 位于 .ph-tabs-row 内（与标题 tabs 同行）');

    const nodeText = await page.evaluate(() => document.querySelector('.gp-node')?.textContent || '');
    assert(nodeText === 'KSampler', `[折叠态] 显示当前节点名 = ${nodeText}（期望 KSampler）`);

    const centers = await page.evaluate(() => {
      const a = document.querySelector('.segment-tabs').getBoundingClientRect();
      const b = document.querySelector('.gp-collapsed').getBoundingClientRect();
      return { tabs: a.top + a.height / 2, prog: b.top + b.height / 2 };
    });
    const dy = Math.abs(centers.tabs - centers.prog);
    assert(dy <= 6, `[折叠态] 进度条与 tabs 垂直居中（Δ=${dy.toFixed(1)}px）`);

    // 5) 核心：生图后布局不变（.page-head 不撑高、.ws-grid 不被下挤）
    const gen = await readLayout(page);
    assert(gen.headH === base.headH, `[布局不变] 生图后 .page-head 高度不变（基线 ${base.headH} → ${gen.headH}px）`);
    assert(gen.gridTop === base.gridTop, `[布局不变] 生图后 .ws-grid offsetTop 不变（基线 ${base.gridTop} → ${gen.gridTop}px，未被下挤）`);

    await scrollTop(page);
    await page.screenshot({ path: `${REC}/t2i_progress_collapsed.png` });

    // 6) 展开浮层
    await page.click('.gp-collapsed');
    await page.waitForSelector('.gp-detail', { state: 'visible', timeout: 5000 });
    await page.waitForTimeout(300);

    const detailPos = await page.evaluate(() => getComputedStyle(document.querySelector('.gp-detail')).position);
    assert(detailPos === 'absolute', `[展开态] .gp-detail 为绝对定位浮层（position=${detailPos}）`);

    // 浮层定位与完整性：顶部在 header 下方，底部 stage-panel 在视口内不被裁切
    const detailRect = await page.evaluate(() => {
      const d = document.querySelector('.gp-detail').getBoundingClientRect();
      const head = document.querySelector('.page-head').getBoundingClientRect();
      const panel = document.querySelector('.gp-detail .stage-panel');
      const pr = panel ? panel.getBoundingClientRect() : null;
      return {
        dTop: d.top, headBottom: head.bottom,
        panelBottom: pr ? pr.bottom : null,
        panelVisible: pr ? (pr.bottom <= window.innerHeight && pr.top >= 0) : false,
      };
    });
    assert(detailRect.dTop >= detailRect.headBottom, `[展开态] 浮层位于 header 下方（浮层 top=${detailRect.dTop.toFixed(0)}px ≥ header bottom=${detailRect.headBottom.toFixed(0)}px）`);
    assert(detailRect.panelVisible, `[展开态] 浮层底部 stage-panel 在视口内完整可见（bottom=${detailRect.panelBottom?.toFixed(0)}px）`);

    const open = await readLayout(page);
    assert(open.headH === base.headH, `[布局不变] 展开浮层后 .page-head 高度不变（基线 ${base.headH} → ${open.headH}px）`);
    assert(open.gridTop === base.gridTop, `[布局不变] 展开浮层后 .ws-grid offsetTop 不变（基线 ${base.gridTop} → ${open.gridTop}px）`);

    await page.screenshot({ path: `${REC}/t2i_progress_expanded.png` });
  } finally {
    await session[Symbol.asyncDispose]();
  }

  console.log('\n========== SUMMARY ==========');
  if (fails.length) {
    console.log('FAILURES:\n - ' + fails.join('\n - '));
    process.exit(1);
  } else {
    console.log('ALL ASSERTIONS PASS');
    process.exit(0);
  }
}

main().catch((e) => { console.error('FATAL', e); process.exit(2); });
