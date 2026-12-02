<script setup>
// QQ 官方机器人 · 生产控制台（复用 SnowLuma WebUI 前端 + 本地适配层 8097）
// 说明：前端一行逻辑不改（保真），只改了展示文案/logo；数据由 server/phone_console.py
//       映射我们真实的手机数据源（phone_status/phone_ops）后喂给它。
// 旧版组件 QQOfficialPanel.vue 保留在 /qq-official-legacy，可随时回退。
import { ref, computed, onMounted, onUnmounted } from 'vue'
import PhoneSshConsole from './PhoneSshConsole.vue'
import PhoneWifiConsole from './PhoneWifiConsole.vue'

const CONSOLE_URL = 'http://127.0.0.1:8097/'
const state = ref('loading') // loading | ready | error
const errMsg = ref('')
const frame = ref(null)
let probeTimer = null

// 左侧活动栏（2026-11-30）：官方页多了第二页「SSH 控制端」。
// 为什么不做进内置侧边栏：8097 那套 UI 是第三方**混淆构建产物**（data/snowluma/dist），
// 里面找不到可安全插入的导航表；硬改等于每次上游更新都重打一次，且随时可能整页崩。
// 所以在 iframe 外层加一条自有活动栏 —— 和页面同一套 token（--line/--card/--pur），
// 且 iframe 用 v-show 常挂载，切页回来滚动位置、登录态都还在。
const tab = ref('console') // console | ssh | wifi
function switchTab(t) { tab.value = t }

// ---- 手机实时硬件状态（同源 /api/phone/status，由 8099 代理 phone_status）----
// 用户诉求：顶部那一行要能实时看到手机情况（网速/电量/本地时间/时区/温度…查漏补缺）。
// 数据单一来源 = 手机采集，绝不在此编造；不可用的字段（如电池节点未暴露）显示「—」+ title 说明。
const hw = ref(null)          // 最近一次采集的原始快照
const netRate = ref({ down: null, up: null }) // KB/s，由相邻两次 wlan0 累计字节差分得到
let prevNet = null            // { ts, rxMb, txMb }
let hwTimer = null
const HW_POLL_MS = 5000

function fmtRate(kb) {
  if (kb == null) return '—'
  if (kb >= 1024) return (kb / 1024).toFixed(2) + ' MB/s'
  return kb.toFixed(1) + ' KB/s'
}

function fmtNum(v, unit, digits = 0) {
  if (v == null || v === '') return '—'
  return Number(v).toFixed(digits) + unit
}

function fmtBattery() {
  if (!hw.value || hw.value.battery_available !== true || hw.value.battery_percent == null) return '—'
  return Math.round(hw.value.battery_percent) + '%'
}

// ---------------------------------------------------------------------------
// 供电状态（2026-11-30）
//
// 用户问：「电量获取不到的话，看看能不能获取到充电状态，是否充电中」。
// 上机查清的事实：这台小米6/pMOS **一个 battery 节点都没有** —— 内核
// `qcom-fg ... Couldn't read CHG base address from dt` → 燃料计 probe 失败(-22)，
// 且设备树把 `charger@1000` 写成 status=disabled。所以 `power_supply/` 是空目录，
// **充电状态同样拿不到**（Charging 正是充电驱动上报的）。
//
// 能拿到的只有 UDC state：它证明「USB 线在位 + 主机给了 VBUS 并完成枚举」，
// 但不等于「正在充电」（假充电器不给数据会漏报、充满了也不报）。
// 所以这里严格分开显示，绝不把 USB 连接冒充成充电中。
// ---------------------------------------------------------------------------
const CHARGE_TEXT = {
  Charging: '充电中',
  Full: '已充满',
  Discharging: '放电中',
  'Not charging': '未充电',
  Unknown: '未知',
}
const BATTERY_REASON = {
  fuelgauge_probe_failed: '内核燃料计驱动 probe 失败（设备树缺 CHG base address）',
  charger_disabled_in_dt: '设备树把充电节点设成了 disabled',
  no_power_supply_node: '内核没有建出 power_supply 节点',
}

// 充电状态原文（只有 power_supply 存在时才有值）
const chargeRaw = computed(() => (hw.value && hw.value.battery_status) || '')
// 标签 + 值：优先真正的充电状态；其次退到 USB 在位；都没有就说未连
const chargeLabel = computed(() => (chargeRaw.value ? '充' : 'USB'))
const chargeValue = computed(() => {
  if (chargeRaw.value) return CHARGE_TEXT[chargeRaw.value] || chargeRaw.value
  if (!hw.value) return '—'
  return hw.value.usb_connected ? '已连' : '未连'
})
const chargeCls = computed(() => {
  if (chargeRaw.value === 'Charging' || chargeRaw.value === 'Full') return 'is-charging'
  return chargeRaw.value ? '' : 'is-usb'
})
const chargeTip = computed(() => {
  if (chargeRaw.value) return '充电状态（由 power_supply 上报）：' + chargeRaw.value
  const st = (hw.value && hw.value.usb_udc_state) || ''
  if (hw.value && hw.value.usb_connected) {
    return 'USB 线在位且已被主机枚举（UDC: ' + st + '）。' +
      '本机电源驱动未启用，读不到「是否真的在充电」—— 只给电不给数据的充电头会漏报，充满了也不报。'
  }
  return 'USB 未连（UDC: ' + (st || '无节点') + '）'
})
const batteryTip = computed(() => {
  if (hw.value && hw.value.battery_available) return '手机电量'
  const why = BATTERY_REASON[(hw.value && hw.value.battery_reason) || ''] ||
    '电池节点未暴露'
  return '电量读不到：' + why + '。这不是前端故障，是内核没建出电池节点；' +
    '旁边只能显示 USB 线是否在位。'
})

function fmtUptime(sec) {
  if (sec == null) return '—'
  sec = Math.floor(sec)
  const d = Math.floor(sec / 86400)
  const h = Math.floor((sec % 86400) / 3600)
  const m = Math.floor((sec % 3600) / 60)
  return (d ? d + '天' : '') + h + '时' + m + '分'
}

async function pollHardware() {
  try {
    const r = await fetch('/api/phone/status', { cache: 'no-store' })
    const d = await r.json()
    if (!d || d.ok !== true) { hw.value = null; return }
    hw.value = d
    const w = d.wlan0 || {}
    if (typeof w.rx_mb === 'number' && typeof w.tx_mb === 'number') {
      const now = Date.now()
      if (prevNet && now > prevNet.ts) {
        const sec = (now - prevNet.ts) / 1000
        const drx = w.rx_mb - prevNet.rxMb
        const dtx = w.tx_mb - prevNet.txMb
        // 累计值只增不减；设备重启归零会得负值，此时不当场造速率，显示 —
        netRate.value = {
          down: drx >= 0 ? (drx * 1024) / sec : null,
          up: dtx >= 0 ? (dtx * 1024) / sec : null,
        }
      }
      prevNet = { ts: now, rxMb: w.rx_mb, txMb: w.tx_mb }
    }
  } catch (e) {
    // 采集失败不清除上次值：保留最后已知状态，避免顶部条闪烁
  }
}

async function probe(tries = 1) {
  try {
    const r = await fetch(CONSOLE_URL, { mode: 'no-cors', cache: 'no-store' })
    state.value = 'ready' // no-cors 的 opaque 响应也算通
    return true
  } catch (e) {
    if (tries < 6) {
      probeTimer = setTimeout(() => probe(tries + 1), 1200)
      return false
    }
    state.value = 'error'
    errMsg.value = '本地控制台适配服务（8097）未启动。请在项目根目录运行：python server/phone_console.py'
    return false
  }
}

function reload() {
  if (frame.value) frame.value.src = CONSOLE_URL + '?t=' + Date.now()
}

onMounted(() => {
  probe()
  pollHardware()
  hwTimer = setInterval(pollHardware, HW_POLL_MS)
})
onUnmounted(() => {
  if (probeTimer) clearTimeout(probeTimer)
  if (hwTimer) clearInterval(hwTimer)
})
</script>

<template>
  <div class="console-shell">
    <div class="console-bar">
      <div class="cb-left">
        <span class="cb-dot" :class="state"></span>
        <b>QQ 官方机器人 · 生产控制台</b>
      </div>

      <!-- 手机状态栏：单行紧凑、无气泡，像手机顶部状态栏。数据来自 /api/phone/status，每 5s 刷新 -->
      <!-- 2026-11-30 用户「把硬件的各个元素改成固定宽度，可见视觉效果不变」：
           每项一个固定槽位（.w-* 类的 width），数值变化时槽位不跳，邻居不再跟着左右抖。
           宽度按该项「真实可能出现的最长内容」实测留位；电量/供电两项按状态切换槽宽
           （电池节点可用才需要宽槽，本机读不到时仍是 25px，和现在一模一样）。 -->
      <div class="sb" v-if="hw && hw.ok">
        <span class="sb-i w-ip" title="手机 WiFi IP">{{ hw.wlan0?.ip || '—' }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-rate" title="WiFi 实时下载 / 上传速率（相邻采样差分）">
          <em>↓</em>{{ fmtRate(netRate.down) }} <em>↑</em>{{ fmtRate(netRate.up) }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i" :class="hw.battery_available ? 'w-bat' : 'w-bat-off'" :title="batteryTip">
          <em>电</em>{{ fmtBattery() }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i" :class="[chargeCls, chargeRaw ? 'w-chg' : 'w-chg-usb']" :title="chargeTip">
          <em>{{ chargeLabel }}</em>{{ chargeValue }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-time" title="手机本地时间">
          {{ (hw.local_time || '—').replace(/\s+(CST|UTC[+-]\d+)$/, '') }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-tz" :title="'UTC 偏移 ' + (hw.tz_offset || '—')">
          {{ hw.timezone || '—' }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-temp" title="SoC 温度"><em>温</em>{{ fmtNum(hw.temp_c, '°', 1) }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-cpu" title="CPU 使用率"><em>CPU</em>{{ fmtNum(hw.cpu_percent, '%', 1) }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-mem" title="内存使用率"><em>内存</em>{{ fmtNum(hw.mem_percent, '%', 1) }}</span>
        <span class="sb-sep">·</span>
        <span class="sb-i w-up" title="系统运行时长"><em>运行</em>{{ fmtUptime(hw.uptime_s) }}</span>
      </div>
      <div class="sb sb-off" v-else>
        <span class="sb-i">{{ hw && hw.ok === false ? '手机采集失败' : '正在读取手机状态…' }}</span>
      </div>

      <div class="cb-right">
        <!-- 页面切换（2026-11-30）：控制台 / SSH 控制端。
             没做成左侧竖排侧边栏：iframe 里那套 UI 自带一条图标侧边栏，
             再并一条竖条会变成「两条竖条挤在一起」，反而更乱。
             这里复用顶部已有的按钮元素（同 12px/圆角/--line 边框）做分段控件。 -->
        <div class="cb-tabs" role="tablist" aria-label="页面切换">
          <button class="cb-tab" type="button" role="tab"
                  :class="{ on: tab === 'console' }"
                  :aria-selected="tab === 'console'" @click="switchTab('console')">控制台</button>
          <button class="cb-tab" type="button" role="tab"
                  :class="{ on: tab === 'ssh' }"
                  :aria-selected="tab === 'ssh'" @click="switchTab('ssh')">SSH 控制端</button>
          <button class="cb-tab" type="button" role="tab"
                  :class="{ on: tab === 'wifi' }"
                  :aria-selected="tab === 'wifi'" @click="switchTab('wifi')">WiFi 管理</button>
        </div>
        <a class="cb-link" href="/qq-official-legacy" title="回到旧版控制台">旧版</a>
        <button class="cb-btn" :class="{ off: tab !== 'console' }" :disabled="tab !== 'console'"
                @click="reload" title="重新加载控制台">↻ 刷新</button>
        <a class="cb-btn" :class="{ off: tab !== 'console' }" :href="CONSOLE_URL" target="_blank"
           :tabindex="tab !== 'console' ? -1 : 0" title="在新窗口打开">↗ 新窗口</a>
      </div>
    </div>

    <div class="console-body">
      <div class="console-main">
        <div v-if="state === 'loading' && tab === 'console'" class="console-state">
          <div class="spin"></div>
          <p>正在连接本地控制台…</p>
        </div>
        <div v-else-if="state === 'error' && tab === 'console'" class="console-state err">
          <p class="big">⚠ 控制台服务未就绪</p>
          <p>{{ errMsg }}</p>
        </div>
        <iframe
          v-show="state === 'ready' && tab === 'console'"
          ref="frame"
          class="console-frame"
          :src="CONSOLE_URL"
          title="QQ 官方机器人生产控制台"
          allow="clipboard-write"
        ></iframe>
        <!-- SSH 页用 v-show 常挂载：切回来历史输出还在，不用重打 -->
        <PhoneSshConsole v-show="tab === 'ssh'" />
        <!-- WiFi 页同样常挂载：轮询在挂载期跑，切回来状态是新的 -->
        <PhoneWifiConsole v-show="tab === 'wifi'" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.console-shell { width:100%; height:calc(100vh - 120px); min-height:560px; display:flex; flex-direction:column;
  box-sizing:border-box; }
/* 2026-11-30 加第三页签后右侧工具条变宽 85px，会把固定宽状态栏挤出缺口。
   不改字号/颜色/内容（视觉不变），只收紧纯装饰性间距把这段宽度补回来。 */
.console-bar { display:flex; align-items:center; gap:10px; flex-wrap:nowrap;
  padding:8px 4px 8px 6px; margin-bottom:8px; min-height:30px; }
.cb-left { display:flex; align-items:center; gap:7px; font-size:13px; flex-shrink:0; }
.cb-left b { color:var(--txt); font-weight:600; white-space:nowrap; }
/* 手机状态栏：像手机顶部状态栏那样，单行紧凑、无气泡、细分隔点、tabular 数字 */
.sb { display:flex; align-items:center; gap:4px; flex-wrap:nowrap; white-space:nowrap;
  font-size:11.5px; color:var(--sub); line-height:1.4; overflow:hidden; }
.sb-i { color:var(--sub); font-variant-numeric:tabular-nums;
  /* 固定槽位：内容变化不再改变自身宽度，邻居也不跟着左右跳 */
  flex:0 0 auto; overflow:hidden; white-space:nowrap; }
/* 每项槽宽 = 该项真实最长内容实测值（.sb 的 font-size 是固定 11.5px，不随 --app-font-size 变，
   所以这里用 px；以后改字号要同步重量）。tab 数字靠 tabular-nums 保证等宽，值变时不会抖。 */
.w-ip   { width:69px; }   /* 192.168.0.50（静态地址） */
.w-rate { width:145px; }  /* 实测最宽「↓1023.9 KB/s ↑1023.9 KB/s」=144.2px，再留 1px */
.w-bat  { width:46px; }   /* 电 100% —— 仅电池节点可用时启用 */
.w-bat-off { width:25px; }/* 电—（本机读不到电池时的实际宽度，与改造前一致） */
.w-chg  { width:72px; }   /* 充 充电中 */
.w-chg-usb { width:46px; }/* USB 已连（本机实际显示的就是这个） */
.w-time { width:114px; }  /* 2026-11-30 13:41:15 */
.w-tz   { width:79px; }   /* Asia/Shanghai */
.w-temp { width:45px; }   /* 温 36.9° / 温-10.5° */
.w-cpu  { width:63px; }   /* CPU 100.0% */
.w-mem  { width:64px; }   /* 内存 100.0% */
.w-up   { width:92px; }   /* 运行1天12时59分 */
.sb-i em { color:var(--sub); font-style:normal; opacity:.72; margin-right:2px; font-size:10.5px; }
/* 供电态：真充电（power_supply 有报）才用绿色；USB 在位只做中性提示，不冒充充电 */
.sb-i.is-charging { color:var(--green,#3ddc97); }
.sb-i.is-charging em { color:var(--green,#3ddc97); opacity:.85; }
.sb-i.is-usb { color:var(--txt2,var(--sub)); }
/* 分隔点只是装饰：缩到 10px + 左右各收 1px，把省下的宽度让给「速率/CPU/内存」这些
   真的需要槽位的项 —— 宁可点挤一点，也不能把数字切掉。 */
.sb-sep { color:var(--line); opacity:.9; font-size:10px; margin:0 -1px; }
.sb-off .sb-i { opacity:.8; }
.cb-dot { width:8px; height:8px; border-radius:50%; background:var(--warn); box-shadow:0 0 0 3px rgba(255,176,32,.15); flex-shrink:0; }
.cb-dot.ready { background:var(--green,#3ddc97); box-shadow:0 0 0 3px rgba(61,220,151,.15); }
.cb-dot.error { background:var(--p5-red,var(--warn)); }
.cb-right { display:flex; align-items:center; gap:6px; margin-left:auto; flex-shrink:0; }
.cb-btn, .cb-link { padding:6px 9px; font-size:12px; border-radius:8px; border:1px solid var(--line);
  background:var(--card-2); color:var(--txt); cursor:pointer; text-decoration:none; transition:var(--dur-fast); }
.cb-btn:hover, .cb-link:hover { border-color:var(--pur); }
.console-frame { flex:1; width:100%; min-height:0; border:1px solid var(--line); border-radius:12px; background:var(--card);
  overflow:hidden; }
/* ---- 左侧活动栏 + 主区（2026-11-30 新增 SSH 页）---- */
.console-body { flex:1; min-height:0; display:flex; gap:10px; }
.console-main { flex:1; min-width:0; min-height:0; display:flex; flex-direction:column; }
/* 页面切换：和 .cb-btn 完全同款（12px / 8px 圆角 / --line 边框），拼成分段控件 */
.cb-tabs { display:flex; align-items:center; border:1px solid var(--line); border-radius:8px;
  background:var(--card-2); padding:2px; gap:2px; }
.cb-tab { padding:4px 8px; font-size:12px; line-height:1.35; border:0; border-radius:6px;
  background:transparent; color:var(--sub); cursor:pointer; transition:var(--dur-fast); white-space:nowrap; }
.cb-tab:hover { color:var(--txt); }
.cb-tab.on { background:var(--card); color:var(--pur); font-weight:600;
  box-shadow:0 1px 2px rgba(0,0,0,.06); }
.cb-btn.off, .cb-link.off { opacity:.4; pointer-events:none; }
.console-state { flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center;
  gap:14px; border:1px dashed var(--line); border-radius:12px; color:var(--sub); font-size:13px; text-align:center; padding:24px; }
.console-state .big { font-size:16px; color:var(--txt); font-weight:600; }
.console-state.err p { max-width:560px; line-height:1.7; }
.spin { width:30px; height:30px; border:3px solid var(--line); border-top-color:var(--pur);
  border-radius:50%; animation:spin .8s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }
</style>
