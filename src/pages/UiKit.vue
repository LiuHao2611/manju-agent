<template>
  <div class="u2-root uikit" :data-density="density">
    <header class="uikit__head">
      <div class="u2-row">
        <div>
          <div class="uikit__kicker">UI LANGUAGE v2 · COMPONENT BASELINE</div>
          <h1>组件基线</h1>
        </div>
        <div class="u2-grow" />
        <span class="u2-tag u2-tag--pk">预览环境</span>
        <UiSeg v-model="density" :options="[{ value: 'compact', label: '紧凑' }, { value: 'comfy', label: '舒适' }]" />
      </div>
      <p class="uikit__lead">
        四个基础件是后续 01/03/06 界面的共同底座。每个控件都必须有 Normal / Hover / Pressed / Disabled / Focus 五态——
        AI 生成的界面最常见的缺陷不是丑，是只画了 Normal 态。
      </p>
    </header>

    <section class="uikit__sec">
      <h2><span>01</span>按钮</h2>
      <p class="uikit__note">一屏只允许一个米白实心按钮。花钱的动作必须把金额写在按钮里（<code>cost</code> 属性）。</p>
      <div class="uikit__demo">
        <UiButton variant="solid" :cost="12.4">提交生成</UiButton>
        <UiButton>重新生成</UiButton>
        <UiButton variant="primary">确认采用</UiButton>
        <UiButton variant="ghost">跳过</UiButton>
        <UiButton variant="danger">清空档案</UiButton>
        <UiButton disabled :cost="12.4">提交生成</UiButton>
        <UiButton size="sm">小号</UiButton>
        <UiButton size="lg" variant="solid">大号主操作</UiButton>
      </div>
      <div class="uikit__demo">
        <UiButton variant="solid" block style="max-width: 320px" :cost="8.6">宫格批产 8 镜</UiButton>
        <span class="u2-tiny u2-dim">block 撑满容器，用于检查器底部固定操作</span>
      </div>
    </section>

    <section class="uikit__sec">
      <h2><span>02</span>字段</h2>
      <p class="uikit__note">错误优先于提示：同一位置只出现一条，避免两行说明互相稀释。数值类强制等宽（<code>mono</code>）。</p>
      <div class="uikit__grid3">
        <UiField v-model="form.title" label="标题 · 抖音 18/30 字" hint="超出平台上限会在发布检查里标红" />
        <UiField v-model="form.duration" label="时长" type="number" mono placeholder="4.0" />
        <UiField v-model="form.emotion" label="情绪" type="select" :options="emotions" placeholder="未指定" />
        <UiField v-model="form.purpose" label="本场目的" type="textarea" :rows="2" />
        <UiField v-model="form.seed" label="种子" mono placeholder="884213" hint="留空则每次随机" />
        <UiField v-model="form.bad" label="参考图完整度" error="缺 2 张：侧全、背全 → 会预检失败" />
      </div>
      <div class="uikit__demo uikit__demo--line">
        <span class="u2-tiny u2-dim">双向绑定实测：</span>
        <code class="uikit__code">{{ JSON.stringify(form) }}</code>
      </div>
    </section>

    <section class="uikit__sec">
      <h2><span>03</span>分段控件与状态</h2>
      <p class="uikit__note">六个状态覆盖全平台所有对象。新增状态必须回 README 登记，否则会出现「同一意思两种颜色」。</p>
      <div class="uikit__demo">
        <UiSeg v-model="view" :options="['表', '宫格', '导演台']" />
        <span class="u2-tiny u2-dim">当前视图：{{ view }}</span>
      </div>
      <div class="uikit__demo" style="gap: 18px">
        <UiStatus state="draft" />
        <UiStatus state="review" />
        <UiStatus state="ready" />
        <UiStatus state="run" />
        <UiStatus state="fail" />
        <UiStatus state="lock" />
        <UiStatus state="review" label="4 镜待确认" />
      </div>
      <div class="uikit__grid3">
        <div class="u2-card u2-bar u2-bar--ready">
          <div class="u2-row"><b>镜 14 · 过肩</b><div class="u2-grow" /><UiStatus state="ready" /></div>
          <div class="u2-tiny u2-dim" style="margin-top: 6px">相似度 0.86 · 4.0s · ￥0.72</div>
        </div>
        <div class="u2-card u2-bar u2-bar--review">
          <div class="u2-row"><b>镜 09 · 近景</b><div class="u2-grow" /><UiStatus state="review" /></div>
          <div class="u2-tiny u2-dim" style="margin-top: 6px">时长 2.1s，短于要求 3.4s</div>
        </div>
        <div class="u2-card u2-bar u2-bar--fail">
          <div class="u2-row"><b>镜 03 · 全景</b><div class="u2-grow" /><UiStatus state="fail" /></div>
          <div class="u2-tiny u2-dim" style="margin-top: 6px">显存不足 11.2 / 12 GB</div>
        </div>
      </div>
    </section>

    <section class="uikit__sec">
      <h2><span>04</span>纸面：内容与工具的分界</h2>
      <p class="uikit__note">界面用黑体，内容用宋体。这一层区分就是「哪块是戏、哪块是工具」的全部秘密。</p>
      <div class="uikit__paper-wrap">
        <div class="u2-paper">
          <div class="u2-paper__kicker">第 1 集 · 开场钩子</div>
          <h2>落水</h2>
          <div class="u2-paper__meta"><span>时长 92s</span><span>场景 12</span><span>台词 38</span></div>
          <p>雨夜。山门外石阶被雨水泡得发亮。云淮抱着一个湿透的包袱跪在阶下，门内灯火通明。</p>
          <div class="u2-paper__slug"><span>场 1-1　山门外　夜　雨</span><span>第 1 / 12 场</span></div>
          <div class="u2-line">
            <span class="u2-line__who">云淮</span>
            <span class="u2-line__say">三年了。我回来了。</span>
            <span class="u2-line__cue">青年男 · 压抑 · 0.95</span>
          </div>
          <div class="u2-line">
            <span class="u2-line__who">门内</span>
            <span class="u2-line__say">（画外）谁在外头？</span>
            <span class="u2-line__cue">画外音 · 平</span>
          </div>
        </div>
      </div>
    </section>

    <section class="uikit__sec">
      <h2><span>05</span>表格与空状态</h2>
      <p class="uikit__note">表格只用文字 + 状态点，不用图标代替文字；空状态只给下一步，不画插画。</p>
      <div class="uikit__table-wrap">
        <table class="u2-table">
          <thead>
            <tr><th style="width: 60px">镜号</th><th>台词</th><th style="width: 90px">音色</th><th style="width: 60px">时长</th><th style="width: 90px">状态</th></tr>
          </thead>
          <tbody>
            <tr><td class="is-mono">1-3</td><td>这盘棋，从你进门那刻起就是我在下。</td><td class="is-thin">青年男 · 冷</td><td class="is-mono">2.4s</td><td><UiStatus state="ready" /></td></tr>
            <tr class="is-sel"><td class="is-mono">1-3</td><td>你凭什么？你连这扇门都是跪着进来的。</td><td class="is-thin">少女 · 清冷</td><td class="is-mono">1.8s</td><td><UiStatus state="review" /></td></tr>
            <tr><td class="is-mono">1-3</td><td>这玉……你从哪来的？</td><td class="is-thin">未指定</td><td class="is-mono">2.9s</td><td><UiStatus state="fail" label="需重配" /></td></tr>
          </tbody>
        </table>
      </div>
      <div class="uikit__demo">
        <div class="u2-empty">
          <h4>这一集还没有分镜</h4>
          <p>先把场次拆出来，再按场编排镜头。拆场会保留现有台词与场景标记。</p>
          <UiButton variant="solid">拆成本集分镜</UiButton>
        </div>
        <div class="u2-stack" style="gap: 6px">
          <span class="u2-tag">默认</span>
          <span class="u2-tag u2-tag--pk">主角</span>
          <span class="u2-tag u2-tag--warn">待补 4/6</span>
          <span class="u2-tag u2-tag--err">需复核</span>
          <div class="u2-row" style="gap: 5px">
            <span class="u2-chip is-on">过肩</span><span class="u2-chip">中景</span><span class="u2-chip">特写</span>
          </div>
        </div>
      </div>
    </section>

    <footer class="uikit__foot">
      <div class="u2-row">
        <span class="u2-tiny u2-dim">token 单一真源：src/styles/ui-v2.css</span>
        <div class="u2-grow" />
        <span class="u2-tiny u2-dim">设计依据：docs/design/ui/README.md</span>
      </div>
    </footer>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
// 自带 v2 token 与组件样式：不写进 main.js，避免与主线未提交改动纠缠；
// 多个 v2 页面重复 import 会被 Vite 去重。
import '../styles/ui-v2.css'
import UiButton from '../components/ui/UiButton.vue'
import UiField from '../components/ui/UiField.vue'
import UiStatus from '../components/ui/UiStatus.vue'
import UiSeg from '../components/ui/UiSeg.vue'

const density = ref('compact')
const view = ref('宫格')

const emotions = ['平静', '压抑', '克制', '骤变', '颤抖', '讥讽']

const form = reactive({
  title: '她跪着进门，却让整个客栈跪着送她走',
  duration: 4,
  emotion: '压抑',
  purpose: '逼出玉佩来历，让老鸨第一次露出破绽。',
  seed: '',
  bad: '',
})
</script>

<style scoped>
.uikit {
  /* 覆盖旧侧栏与顶栏：旧 body 是 overflow:hidden，页面必须自己在内部滚 */
  position: fixed;
  inset: 0;
  z-index: 3300;
  overflow-y: auto;
  overflow-x: hidden;
  background: var(--u2-void);
  padding: 34px 40px 80px;
}

.uikit__head { max-width: 980px; }
.uikit__kicker {
  font-family: var(--u2-f-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  color: var(--u2-ink-4);
}
.uikit__head h1 {
  font-family: var(--u2-f-read);
  font-size: 34px;
  font-weight: 600;
  letter-spacing: 0.03em;
  margin: 8px 0 10px;
}
.uikit__lead {
  font-size: 13px;
  line-height: 1.9;
  color: var(--u2-ink-2);
  max-width: 62ch;
  margin-top: 14px;
}

.uikit__sec {
  max-width: 1080px;
  margin-top: 44px;
  border-top: 1px solid var(--u2-line);
  padding-top: 18px;
}
.uikit__sec > h2 {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 14px;
  font-weight: 600;
  color: var(--u2-ink);
}
.uikit__sec > h2 span {
  font-family: var(--u2-f-mono);
  font-size: 11px;
  color: var(--u2-primary);
}
.uikit__note {
  font-size: 12px;
  line-height: 1.8;
  color: var(--u2-ink-3);
  margin: 8px 0 16px;
  max-width: 70ch;
}
.uikit__note code {
  font-family: var(--u2-f-mono);
  font-size: 11px;
  color: var(--u2-primary);
  background: var(--u2-panel);
  padding: 1px 5px;
  border-radius: 2px;
}

.uikit__demo {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 16px;
  background: var(--u2-surface);
  border: 1px solid var(--u2-line);
  border-radius: 8px;
  margin-bottom: 10px;
}
.uikit__demo--line { align-items: flex-start; }
.uikit__code {
  font-family: var(--u2-f-mono);
  font-size: 11px;
  color: var(--u2-ink-2);
  line-height: 1.7;
  word-break: break-all;
}

.uikit__grid3 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
  margin-bottom: 10px;
}

.uikit__paper-wrap {
  max-width: 680px;
  background: var(--u2-surface);
  border: 1px solid var(--u2-line);
  border-radius: 10px;
  padding: 18px;
}

.uikit__table-wrap {
  border: 1px solid var(--u2-line);
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 14px;
}

.uikit__foot {
  max-width: 1080px;
  margin-top: 40px;
  padding-top: 14px;
  border-top: 1px solid var(--u2-line);
}

@media (max-width: 720px) {
  .uikit { padding: 22px 16px 60px; }
  .uikit__head h1 { font-size: 26px; }
}
</style>
