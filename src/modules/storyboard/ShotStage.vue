<template>
  <div class="sbs">
    <div class="sbs__bar">
      <span class="sbs__tag">2D 俯视</span>
      <span class="sbs__hint">不用显卡也能排机位；接 3D 视口后同一套机位数据可升级</span>
      <div class="u2-grow" />
      <span v-if="current" class="u2-mono u2-tiny u2-dim">
        当前 {{ current.index }} 镜 · {{ sizeLabel(current.shot_size) }} · {{ current.focal_length || '35mm' }}
      </span>
    </div>

    <div class="sbs__room">
      <div class="sbs__floor" />
      <div class="sbs__wall" />

      <!-- 演员：按当前镜的出场角色摆放 -->
      <div
        v-for="(c, i) in (current?.characters || [])"
        :key="c.character_id"
        class="sbs__actor"
        :style="actorStyle(i, (current?.characters || []).length)"
      >{{ (c.character_name || '?').slice(0, 1) }}</div>

      <!-- 机位：优先用 02 场景布局里的真实坐标；没绑定场景才按索引给示意位 -->
      <div
        v-for="(cam, i) in cameras"
        :key="cam.key"
        class="sbs__cam"
        :class="{ 'is-on': cam.key === current?.camera_pos }"
        :style="camPos(i, cam)"
        :title="cam.real ? '来自场景布局' : '示意位置（未绑定场景）'"
      >{{ cam.key }}</div>

      <!-- 选中机位的视线：朝演员群中心 -->
      <div v-if="current?.camera_pos" class="sbs__sight" :style="sightStyle" />

      <div v-if="!shots.length" class="sbs__empty">
        还没有分镜，机位无处可放。先在宫格里排几镜。
      </div>
    </div>

    <div class="sbs__legend">
      <span><i class="sbs__dot sbs__dot--cam" />机位</span>
      <span><i class="sbs__dot sbs__dot--actor" />演员</span>
      <span class="u2-dim">选中一镜后，机位与出场角色会出现在房间里</span>
      <div class="u2-grow" />
      <span class="u2-mono u2-tiny u2-dim">{{ cameras.length }} 个机位 · {{ shots.length }} 镜</span>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { sizeLabel } from './api.js'

const props = defineProps({
  shots: { type: Array, default: () => [] },
  current: { type: Object, default: null },
  /** 02 场景布局里的真实机位：[{name,x,y,angle}]；未绑定场景时为空 */
  layoutSpots: { type: Array, default: () => [] },
})

// 本场出现过的机位名去重；在 layoutSpots 里能找到的就用真实坐标
const cameras = computed(() => {
  const seen = new Map()
  props.shots.forEach((s) => {
    if (!s.camera_pos || seen.has(s.camera_pos)) return
    const real = props.layoutSpots.find((x) => x.name === s.camera_pos)
    seen.set(s.camera_pos, {
      key: s.camera_pos,
      real: !!real,
      x: real ? real.x : null,
      y: real ? real.y : null,
      angle: real ? real.angle : null,
    })
  })
  return [...seen.values()]
})

const CAM_SPOTS = [
  { left: '12%', top: '62%' },
  { left: '74%', top: '24%' },
  { left: '46%', top: '82%' },
  { left: '84%', top: '70%' },
]
function camPos(i, cam) {
  if (cam?.real) {
    return { left: (cam.x * 100) + '%', top: (cam.y * 100) + '%' }
  }
  const p = CAM_SPOTS[i % CAM_SPOTS.length]
  return { left: p.left, top: p.top }
}

const ACTOR_SPOTS = {
  1: [{ left: '48%', top: '46%' }],
  2: [{ left: '38%', top: '48%' }, { left: '58%', top: '42%' }],
  3: [{ left: '30%', top: '52%' }, { left: '48%', top: '42%' }, { left: '64%', top: '50%' }],
}
function actorStyle(i, total) {
  const arr = ACTOR_SPOTS[Math.min(total, 3)] || ACTOR_SPOTS[1]
  const p = arr[i] || arr[0]
  return { left: p.left, top: p.top }
}

// 视线：从当前机位指向演员群中心（用 CSS transform 算角度做不到精确，这里给一条
// 由机位到房间中心的引线，长度固定——它的作用是「表明这台机器在看哪里」，不是测距）
const sightStyle = computed(() => {
  const idx = Math.max(0, cameras.value.findIndex((c) => c.key === props.current?.camera_pos))
  const cam = cameras.value[idx]
  let left, top, angle
  if (cam?.real) {
    // 真实布局：直接用机位自己的朝向，不再猜「指向房间中心」
    left = (cam.x * 100) + '%'
    top = (cam.y * 100) + '%'
    angle = cam.angle || 0
  } else {
    const p = CAM_SPOTS[idx % CAM_SPOTS.length]
    left = p.left
    top = p.top
    const dx = 48 - parseFloat(p.left)
    const dy = 46 - parseFloat(p.top)
    angle = (Math.atan2(dy, dx) * 180) / Math.PI
  }
  const x0 = parseFloat(left)
  const y0 = parseFloat(top)
  const len = Math.sqrt(Math.pow(48 - x0, 2) + Math.pow(46 - y0, 2)) * 0.9
  return { left, top, width: len + '%', transform: `rotate(${angle}deg)` }
})
</script>

<style scoped>
.sbs { padding: 0 16px 16px; }
.sbs__bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  font-size: 11px;
}
.sbs__tag {
  font-family: var(--u2-f-mono);
  font-size: 9.5px;
  padding: 1px 6px;
  border: 1px solid var(--u2-primary-dim);
  border-radius: 2px;
  color: var(--u2-primary);
}
.sbs__hint { color: var(--u2-ink-4); font-size: 10.5px; }

.sbs__room {
  position: relative;
  height: 360px;
  border: 1px solid var(--u2-line);
  border-radius: 8px;
  overflow: hidden;
  background: radial-gradient(ellipse at 50% 10%, #241e19 0%, #16120f 65%, #120f0c 100%);
}
.sbs__wall {
  position: absolute;
  left: 0; right: 0; top: 0; height: 22%;
  background: linear-gradient(180deg, #1d1813, #171310);
  border-bottom: 1px solid rgba(111, 166, 156, 0.14);
}
.sbs__floor {
  position: absolute;
  left: 0; right: 0; top: 22%; bottom: 0;
  background:
    repeating-linear-gradient(90deg, rgba(111, 166, 156, 0.14) 0 1px, transparent 1px 34px),
    repeating-linear-gradient(0deg, rgba(111, 166, 156, 0.12) 0 1px, transparent 1px 30px);
}

.sbs__actor {
  position: absolute;
  transform: translate(-50%, -50%);
  width: 18px;
  height: 18px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 9px;
  color: var(--u2-ink);
  background: #55463a;
  border: 1px solid #7a6552;
  z-index: 2;
}
.sbs__cam {
  position: absolute;
  transform: translate(-50%, -50%);
  padding: 1px 5px;
  font-family: var(--u2-f-mono);
  font-size: 8.5px;
  border: 1px solid var(--u2-ink-4);
  border-radius: 2px;
  color: var(--u2-ink-3);
  background: rgba(18, 16, 14, 0.7);
  z-index: 3;
}
.sbs__cam.is-on {
  border-color: var(--u2-primary);
  color: var(--u2-primary);
  background: var(--u2-primary-soft);
}
.sbs__sight {
  position: absolute;
  height: 1px;
  background: linear-gradient(to right, var(--u2-primary), transparent);
  transform-origin: left center;
  z-index: 1;
}
.sbs__empty {
  position: absolute;
  left: 50%;
  top: 58%;
  transform: translate(-50%, -50%);
  font-size: 11px;
  color: var(--u2-ink-4);
}

.sbs__legend {
  display: flex;
  align-items: center;
  gap: 14px;
  padding-top: 8px;
  font-size: 10.5px;
  color: var(--u2-ink-3);
}
.sbs__dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; margin-right: 4px; }
.sbs__dot--cam { background: var(--u2-primary); }
.sbs__dot--actor { background: #7a6552; }
</style>
