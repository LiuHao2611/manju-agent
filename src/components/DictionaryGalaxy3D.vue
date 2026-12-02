<script setup>
// =============================================================
// 创意工坊·词典浏览「宇宙视图」3D 渲染（2026-09-05 第三轮）
//
// 设计要点（取自论坛情报综合结论：Three.js 着色器行星 + DOM 标签 front-facing 剔除）：
// - 相机固定不动；拖动只旋转 galaxyGroup（所有星球的父节点），视角不转
// - 滚轮沿固定方向 dolly 缩放；点击星球旋转 galaxy 使其正对相机并展示卡片
// - 卡片/名称标签按 front-facing 朝向淡出（背面的胶囊变暗但仍可见，提示用户拖拽旋转）
// - 性能：像素比封顶 1.5、远端星用低分段、向量复用、卡片总封顶 140、style 只在变化时写
// - 星球外观（花哨）：fresnel 大气辉光（自定义 ShaderMaterial）+ 程序化带状表面 emissiveMap +
//   差异化色相（按分类名 hash 选色）+ 1~2 道赤道环 + 随机轴向倾斜
// - prefers-reduced-motion 降级：自转速度 ×0、出场动画禁用、抗锯齿/像素比降级
// - WebGL 不可用 → emit('webgl-fail') 触发父级 2D 回退
// - 卸载全量 dispose（renderer/geometry/material/RAF/ResizeObserver），避免内存泄漏
// =============================================================
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import * as THREE from 'three'
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js'
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js'
import { ShaderPass } from 'three/examples/jsm/postprocessing/ShaderPass.js'
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js'

const props = defineProps({
  groups: { type: Array, required: true },
  selectedSet: { type: Set, default: () => new Set() },
  scoreMap: { type: Object, default: () => ({}) },
  initialRecent: { type: Array, default: [] },
  searchQuery: { type: String, default: '' },
  autoRotate: { type: Boolean, default: false },
})
const emit = defineEmits(['add', 'focus', 'webgl-fail'])

const containerRef = ref(null)
const canvasRef = ref(null)
const layerRef = ref(null)
const linesRef = ref(null)

let renderer, scene, camera, rafId
let galaxyGroup
let planetObjs = []
let focusedIdx = -1
// 后处理管线（电影级辉光 + 暗角 + 色差）
let composer = null
let bloomPass = null
let finalPass = null
// 星场 Points 与星云
let starPoints = null
let nebulaSprites = []
// 拖动惯性（松手后的角速度，每帧衰减）
let dragVelX = 0
let dragVelY = 0
const focusedName = ref('')
// 子分类聚焦：点卫星后只展示该子分类词条（相机仍锁定行星，因为卫星在公转）
const focusedSub = ref('')
const inSearchMode = ref(false)
const autoRotateOn = ref(false)
function toggleAutoRotate() { autoRotateOn.value = !autoRotateOn.value }
// 灵感星门：随机飞一颗星并自动抓 3 词
const stargateBusy = ref(false)
function stargate() {
  if (stargateBusy.value || !planetObjs.length) return
  // 已聚焦别的星 → 先回概览
  if (focusedIdx >= 0) backToOverview()
  // 随机选一颗（优先选词条数 >= 6 的，避免抽到只有 1-2 词的小星）
  const candidates = planetObjs.filter(p => p.items && p.items.length >= 4)
  const pool = candidates.length ? candidates : planetObjs
  const pick = pool[Math.floor(Math.random() * pool.length)]
  const idx = planetObjs.indexOf(pick)
  stargateBusy.value = true
  // 1.5s 后聚焦到这颗星（让相机飞行动画播完）
  setTimeout(() => {
    if (disposed) return
    focusPlanet(idx)
    // 再 1.2s 后从该星随机抓 3 个未选词条
    setTimeout(() => {
      if (disposed) return
      const sel = props.selectedSet
      const poolItems = (pick.items || []).filter(it => !sel.has(it.key))
      // 随机抽 3 个
      const shuffled = poolItems.slice().sort(() => Math.random() - 0.5).slice(0, 3)
      shuffled.forEach((it, i) => {
        setTimeout(() => {
          if (disposed) return
          emit('add', {
            key: it.key, zh: it.zh, en: it.en,
            hot: it.hot, neg: it.neg,
            group: pick.name, sub: it.sub,
            _group: pick.name,
          })
        }, i * 350)  // 每个间隔 350ms，产生连续飞入的节奏
      })
      // 3s 后解锁按钮
      setTimeout(() => { stargateBusy.value = false }, 2500)
    }, 1200)
  }, 600)
}
// 单颗行星最多渲染多少颗卫星（子分类）：66 个子分类里最多的「画风/服装」也才 6 个，
// 封顶 8 防止数据异常时轨道叠成一团
const MAX_MOONS = 8
// 每颗卫星身上挂几个词条胶囊（球壳上均匀取点，实际只渲染朝向相机的那一半）
const MOON_CHIP_SLOTS = 6
let goalRot = { x: 0, y: 0 }
let camDist = 32
const BASE_DIR = new THREE.Vector3(0, 4, 26).normalize()
const _off = new THREE.Vector3()
const _wp = new THREE.Vector3()
const _ctp = new THREE.Vector3()  // camera → planet
// =============================================================
// 聚焦态·固定展台（"星球图鉴"风格）
// - 聚焦时：相机实时追踪到「星球世界坐标 + 同一方向 × FOCUS_DISTANCE」位置
//           始终看向该星球（星球永远在屏幕中心）
// - 拖动：直接旋转那颗星球本体（mesh.rotation.y 累加），胶囊随之转
// - 滚轮：在 [FOCUS_MIN_DISTANCE, FOCUS_EXIT_DISTANCE] 内缩放；超过 FOCUS_EXIT_DISTANCE 自动退聚焦
// =============================================================
const FOCUS_DISTANCE = 9
const FOCUS_SCALE = 1.15
const FOCUS_MIN_DISTANCE = 4
const FOCUS_EXIT_DISTANCE = 16
const focusedPlanetPos = new THREE.Vector3()  // 聚焦星当前世界坐标（冻结）
const cameraOffsetDir = new THREE.Vector3()   // 聚焦时「星球→相机」方向，聚焦瞬间锁存
const cameraTargetPos = new THREE.Vector3()   // 相机目标位置（每帧 lerp）
const cameraTargetLookAt = new THREE.Vector3()// 相机目标看点（每帧 lerp）
const cameraLookAtPoint = new THREE.Vector3() // 当前平滑后的看点（用于 camera.lookAt）
let resizeObs
let reducedMotion = false
let disposed = false
// 拖动状态
let dragging = false
let dragMoved = false
let lastX = 0, lastY = 0
// pointerdown 挂在容器上（聚焦态星球常被胶囊盖住，从胶囊上起拖也要能转动星球）：
// pointerStartOnCanvas 记录起拖点是否落在 canvas 上——只有它为真且未拖动，抬起才走 raycast 聚焦判定
let pointerStartOnCanvas = false
// 拖动过之后吞掉紧随的 click，避免拖完松手误触发胶囊「添加词条」/标签聚焦
let suppressClick = false
// 卡片渲染缓存：每张卡片上次的 (x, y, opacity) 用于避免无谓 style 写
const _lastCard = new WeakMap()

// =============================================================
// 初始化
// =============================================================
onMounted(() => {
  try {
    const c = document.createElement('canvas')
    if (!c.getContext('webgl2') && !c.getContext('webgl')) throw new Error('WebGL unavailable')
  } catch {
    emit('webgl-fail')
    return
  }

  reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches

  const w = containerRef.value.clientWidth
  const h = containerRef.value.clientHeight
  // 性能：像素比封顶 1.5（2 倍在高 DPR 屏吃显存；视觉差异小）
  const pixelRatio = Math.min(window.devicePixelRatio || 1, reducedMotion ? 1 : 1.5)

  renderer = new THREE.WebGLRenderer({
    canvas: canvasRef.value,
    // 抗锯齿只在低 DPR 启用（DPR=1.5 时浏览器/驱动已够平滑，关 AA 省一档 fillrate）
    antialias: !reducedMotion && pixelRatio < 1.5,
    alpha: true,
    powerPreference: 'high-performance',
  })
  renderer.setPixelRatio(pixelRatio)
  renderer.setSize(w, h, false)
  renderer.setClearColor(0x010206, 1)  // 深空纯黑（SpaceX 式：接近 #000，只留 1% 蓝灰）

  scene = new THREE.Scene()
  scene.fog = new THREE.FogExp2(0x06070d, 0.012)

  galaxyGroup = new THREE.Group()
  scene.add(galaxyGroup)

  camera = new THREE.PerspectiveCamera(55, w / h, 0.1, 200)
  camera.position.copy(BASE_DIR).multiplyScalar(camDist)
  camera.lookAt(0, 0, 0)
  // 相机目标初始为概览位（tick 里每帧 lerp 到 target，初始已对齐故不动）
  cameraTargetPos.copy(BASE_DIR).multiplyScalar(camDist)
  cameraTargetLookAt.set(0, 0, 0)
  cameraLookAtPoint.set(0, 0, 0)

  // 电影感色调映射
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.05

  // 后处理管线：RenderPass → UnrealBloom（辉光）→ finalPass（暗角+色差）→ OutputPass
  if (!reducedMotion) {
    composer = new EffectComposer(renderer)
    composer.addPass(new RenderPass(scene, camera))
    bloomPass = new UnrealBloomPass(
      new THREE.Vector2(w, h),
      0.32,   // strength（大幅降：只让大气边缘和恒星点辉光）
      0.45,   // radius
      0.55,   // threshold（高阈值：只让最亮的像素辉光，不糊整个星球）
    )
    composer.addPass(bloomPass)
    // 自定义 final pass：vignette 暗角 + 轻微径向色差（电影镜头感）
    finalPass = new ShaderPass({
      uniforms: {
        tDiffuse: { value: null },
        uVignette: { value: 1.05 },
        uChromatic: { value: 0.0012 },
      },
      vertexShader: `
        varying vec2 vUv;
        void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }
      `,
      fragmentShader: `
        uniform sampler2D tDiffuse;
        uniform float uVignette;
        uniform float uChromatic;
        varying vec2 vUv;
        void main() {
          vec2 d = vUv - 0.5;
          float r2 = dot(d, d);
          // 径向色差：边缘 R/B 通道轻微偏移
          vec2 off = d * uChromatic * (0.5 + r2 * 2.0);
          float r = texture2D(tDiffuse, vUv + off).r;
          float g = texture2D(tDiffuse, vUv).g;
          float b = texture2D(tDiffuse, vUv - off).b;
          vec3 col = vec3(r, g, b);
          // 暗角
          float vig = smoothstep(0.95, 0.25, r2 * uVignette);
          col *= mix(0.55, 1.0, vig);
          gl_FragColor = vec4(col, 1.0);
        }
      `,
    })
    composer.addPass(finalPass)
    composer.addPass(new OutputPass())
  }

  // 灯光（SpaceX 式克制：单侧主光产生真实明暗交界线，弱环境光让暗部不死黑）
  scene.add(new THREE.AmbientLight(0x3a4560, 0.35))  // 冷蓝灰环境光
  const dir = new THREE.DirectionalLight(0xf0f0fa, 1.6)  // 主光：光谱白，强对比
  dir.position.set(8, 12, 10)
  scene.add(dir)
  // 弱冷补光（从反方向给暗部一点反光，模拟太空环境）
  const rimLight = new THREE.DirectionalLight(0x6a8aff, 0.25)
  rimLight.position.set(-8, -4, -6)
  scene.add(rimLight)

  buildStarField()
  buildNebula()
  buildPlanets()
  // 初次渲染：构建名称标签层（胶囊在聚焦/搜索时才出现）
  rebuildCardLayer()

  // pointerdown 挂容器：聚焦态星球常被胶囊盖住，从胶囊上起拖同样要能转动星球
  containerRef.value.addEventListener('pointerdown', onPointerDown)
  // 捕获阶段拦 click：拖动过就别让胶囊/标签响应
  containerRef.value.addEventListener('click', onClickCapture, true)
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  // wheel / dblclick 也挂容器：胶囊是 canvas 的兄弟节点，盖在 canvas 上时事件不会冒泡到 canvas
  containerRef.value.addEventListener('wheel', onWheel, { passive: false })
  containerRef.value.addEventListener('dblclick', backToOverview)

  resizeObs = new ResizeObserver(onResize)
  resizeObs.observe(containerRef.value)

  rafId = requestAnimationFrame(tick)

  // 调试/验收接口：聚焦态固定展台的机器判定数据源
  canvasRef.value.__galaxyDebug = {
    frame: () => _frames,
    rotation: () => ({ x: galaxyGroup.rotation.x, y: galaxyGroup.rotation.y }),
    camera: () => ({ x: camera.position.x, y: camera.position.y, z: camera.position.z }),
    count: () => planetObjs.length,
    camDist: () => camDist,
    focusedIdx: () => focusedIdx,
    // 聚焦星球：相机到它的距离 + 屏幕投影位置（验证"固定在中心 & 固定缩放"）
    focusedPlanet: () => {
      if (focusedIdx < 0) return null
      const p = planetObjs[focusedIdx]
      if (!p) return null
      p.threeGroup.getWorldPosition(_wp)
      const dist = camera.position.distanceTo(_wp)
      const ndc = _wp.clone().project(camera)
      const el = containerRef.value
      return {
        idx: focusedIdx,
        name: p.name,
        camDistToPlanet: dist,
        ndcX: ndc.x,
        ndcY: ndc.y,
        px: (ndc.x * 0.5 + 0.5) * el.clientWidth,
        py: (-ndc.y * 0.5 + 0.5) * el.clientHeight,
        dragRotY: p.dragRotY,
        currentScale: p.currentScale,
      }
    },
    // 卫星胶囊：屏幕位置 + 到所属卫星屏幕位置的像素距离（验证胶囊真的挂在卫星身上）
    moonChips: () => {
      const el = containerRef.value
      if (!el) return []
      const cr = el.getBoundingClientRect()
      const out = []
      for (const c of cardEls.value) {
        if (!c.moon) continue
        c.moon.mesh.getWorldPosition(_wp)
        const ndc = _wp.clone().project(camera)
        const mx = (ndc.x * 0.5 + 0.5) * el.clientWidth
        const my = (-ndc.y * 0.5 + 0.5) * el.clientHeight
        const r = c.el.getBoundingClientRect()
        const cx = r.left - cr.left + r.width / 2
        const cy = r.top - cr.top + r.height / 2
        out.push({
          sub: c.moon.name,
          zh: c.el.querySelector('.g-chip-zh') ? c.el.querySelector('.g-chip-zh').textContent : '',
          opacity: parseFloat(c.el.style.opacity || '0'),
          dist: Math.hypot(cx - mx, cy - my),
        })
      }
      return out
    },
  }
})

onBeforeUnmount(() => { dispose() })

watch(() => props.selectedSet, () => { forceCardUpdate() }, { deep: false })
watch(() => props.searchQuery, () => applySearchMode())
watch(() => props.groups, () => { if (inSearchMode.value) applySearchMode(true) })
watch(() => props.autoRotate, (v) => { autoRotateOn.value = !!v })

// =============================================================
// 场景构建
// =============================================================
function buildStarField() {
  // 升级：真 Points shader 软点 + 颜色温度（蓝白/暖黄）+ 闪烁 twinkle
  const COUNT = reducedMotion ? 900 : 2200
  const positions = new Float32Array(COUNT * 3)
  const colors = new Float32Array(COUNT * 3)
  const sizes = new Float32Array(COUNT)
  const phases = new Float32Array(COUNT)
  const cCool = new THREE.Color(0xbcd4ff)   // 蓝白
  const cWarm = new THREE.Color(0xffe6c2)   // 暖黄
  const cWhite = new THREE.Color(0xffffff)
  for (let i = 0; i < COUNT; i++) {
    // 均匀球壳分布，半径 30~110
    const r = 30 + Math.random() * 80
    const u = Math.random() * 2 - 1
    const t = Math.random() * Math.PI * 2
    const s = Math.sqrt(1 - u * u)
    positions[i * 3 + 0] = r * s * Math.cos(t)
    positions[i * 3 + 1] = r * u
    positions[i * 3 + 2] = r * s * Math.sin(t)
    // 颜色：60% 蓝白 / 25% 暖黄 / 15% 纯白
    const pick = Math.random()
    const c = pick < 0.6 ? cCool : pick < 0.85 ? cWarm : cWhite
    const dim = 0.55 + Math.random() * 0.45
    colors[i * 3 + 0] = c.r * dim
    colors[i * 3 + 1] = c.g * dim
    colors[i * 3 + 2] = c.b * dim
    sizes[i] = 0.6 + Math.random() * 2.2
    phases[i] = Math.random() * Math.PI * 2
  }
  const geo = new THREE.BufferGeometry()
  geo.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  geo.setAttribute('aColor', new THREE.BufferAttribute(colors, 3))
  geo.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1))
  geo.setAttribute('aPhase', new THREE.BufferAttribute(phases, 1))
  const mat = new THREE.ShaderMaterial({
    uniforms: { uTime: { value: 0 }, uPixelRatio: { value: renderer.getPixelRatio() } },
    vertexShader: `
      attribute vec3 aColor;
      attribute float aSize;
      attribute float aPhase;
      uniform float uTime;
      uniform float uPixelRatio;
      varying vec3 vColor;
      varying float vTw;
      void main() {
        vColor = aColor;
        // 闪烁：sin(time*speed + phase) 0.5~1.0
        vTw = 0.6 + 0.4 * sin(uTime * (0.6 + aPhase * 0.3) + aPhase * 6.2831);
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = aSize * uPixelRatio * (140.0 / -mv.z);
        gl_Position = projectionMatrix * mv;
      }
    `,
    fragmentShader: `
      varying vec3 vColor;
      varying float vTw;
      void main() {
        // 圆形软点：距圆心半径衰减，边缘羽化
        vec2 d = gl_PointCoord - vec2(0.5);
        float r = length(d);
        if (r > 0.5) discard;
        float alpha = smoothstep(0.5, 0.05, r);
        gl_FragColor = vec4(vColor, alpha * vTw);
      }
    `,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  })
  starPoints = new THREE.Points(geo, mat)
  starPoints.frustumCulled = false
  scene.add(starPoints)
}

// 大尺度银河尘埃：3 个极淡冷灰径向渐变 sprite（不是彩色星云，是真实银河那种微光）
function buildNebula() {
  const palette = [
    { color: 0x2a3a55, pos: [-38, 12, -30], scale: 80, opacity: 0.045 },
    { color: 0x354560, pos: [42, -10, -20], scale: 70, opacity: 0.035 },
    { color: 0x253550, pos: [0, -18, 38], scale: 65, opacity: 0.030 },
  ]
  for (const n of palette) {
    const cv = document.createElement('canvas')
    cv.width = cv.height = 256
    const ctx = cv.getContext('2d')
    const grad = ctx.createRadialGradient(128, 128, 0, 128, 128, 128)
    const c = new THREE.Color(n.color)
    const rgb = `${Math.floor(c.r * 255)},${Math.floor(c.g * 255)},${Math.floor(c.b * 255)}`
    grad.addColorStop(0, `rgba(${rgb},0.9)`)
    grad.addColorStop(0.4, `rgba(${rgb},0.35)`)
    grad.addColorStop(1, `rgba(${rgb},0)`)
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 256, 256)
    const tex = new THREE.CanvasTexture(cv)
    const mat = new THREE.SpriteMaterial({
      map: tex, transparent: true, opacity: n.opacity,
      blending: THREE.AdditiveBlending, depthWrite: false, fog: false,
    })
    const sp = new THREE.Sprite(mat)
    sp.position.set(...n.pos)
    sp.scale.set(n.scale, n.scale, 1)
    nebulaSprites.push(sp)
    scene.add(sp)
  }
}

function fibonacciSphere(count, radius) {
  const out = []
  const golden = Math.PI * (3 - Math.sqrt(5))
  for (let i = 0; i < count; i++) {
    const y = 1 - (i / Math.max(1, count - 1)) * 2
    const r = Math.sqrt(1 - y * y)
    const theta = golden * i
    out.push(new THREE.Vector3(
      Math.cos(theta) * r * radius,
      y * radius,
      Math.sin(theta) * r * radius,
    ))
  }
  return out
}

// 程序化星球表面贴图（真实天体风格，4 种行星类型按 seed 分配）
// 设计参考：NASA/JPL 真实行星照片 + SpaceX 式低饱和克制配色
//   0-0.25  类地行星（地球型：深蓝海洋 + 灰绿陆地 + 白云层）
//   0.25-0.5 气态巨星（木星型：米黄横向云带 + 风暴斑）
//   0.5-0.75 冰巨星（海王星型：浅蓝灰白 + 极淡云带）
//   0.75-1.0 岩石行星（月球型：灰褐 + 陨石坑）
function makePlanetTexture(seedHue, isMain) {
  const W = 512, H = 256
  const cv = document.createElement('canvas')
  cv.width = W; cv.height = H
  const ctx = cv.getContext('2d')
  const t = ((seedHue % 1) + 1) % 1
  const type = t < 0.25 ? 'terrestrial' : t < 0.5 ? 'gas' : t < 0.75 ? 'ice' : 'rocky'

  // ---------- 基底 ----------
  if (type === 'terrestrial') {
    // 海洋：深蓝灰（低饱和，不是鲜艳蓝）
    ctx.fillStyle = '#1a2a3a'
    ctx.fillRect(0, 0, W, H)
    // 陆地板块：灰绿/褐色，用多层径向渐变拼出大陆轮廓
    const continents = 14 + Math.floor(t * 8)
    for (let i = 0; i < continents; i++) {
      const x = Math.random() * W
      const y = H * 0.2 + Math.random() * H * 0.6
      const r = 20 + Math.random() * 50
      const isGreen = Math.random() < 0.6
      const g = ctx.createRadialGradient(x, y, 0, x, y, r)
      g.addColorStop(0, isGreen ? 'rgba(72,94,62,0.85)' : 'rgba(104,88,66,0.85)')
      g.addColorStop(0.6, isGreen ? 'rgba(58,78,52,0.5)' : 'rgba(88,74,56,0.5)')
      g.addColorStop(1, 'rgba(0,0,0,0)')
      ctx.fillStyle = g
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill()
    }
    // 云层：白色半透横带
    for (let i = 0; i < 24; i++) {
      const y = Math.random() * H
      const w = 40 + Math.random() * 120
      const x = Math.random() * W
      ctx.fillStyle = `rgba(240,240,245,${0.08 + Math.random() * 0.12})`
      ctx.beginPath(); ctx.ellipse(x, y, w, 4 + Math.random() * 6, 0, 0, Math.PI * 2); ctx.fill()
    }
  } else if (type === 'gas') {
    // 气态巨星：横向云带（米黄/浅棕明暗交替）
    const bands = 12
    for (let y = 0; y < H; y++) {
      const band = Math.sin(y * 0.08) * 0.5 + Math.sin(y * 0.21 + 1.3) * 0.3 + Math.sin(y * 0.4) * 0.15
      const lightness = 42 + band * 14
      const hue = 32 + Math.sin(y * 0.05) * 10  // 米黄偏棕
      ctx.fillStyle = `hsl(${hue}, 22%, ${lightness}%)`
      ctx.fillRect(0, y, W, 1)
    }
    // 大红斑（风暴椭圆）
    const spotX = W * (0.3 + Math.random() * 0.4)
    const spotY = H * (0.45 + Math.random() * 0.2)
    const g = ctx.createRadialGradient(spotX, spotY, 0, spotX, spotY, 30)
    g.addColorStop(0, 'rgba(168,88,58,0.7)')
    g.addColorStop(0.7, 'rgba(148,72,48,0.4)')
    g.addColorStop(1, 'rgba(0,0,0,0)')
    ctx.fillStyle = g
    ctx.beginPath(); ctx.ellipse(spotX, spotY, 35, 14, 0, 0, Math.PI * 2); ctx.fill()
  } else if (type === 'ice') {
    // 冰巨星：浅蓝灰白基底
    const grad = ctx.createLinearGradient(0, 0, 0, H)
    grad.addColorStop(0, '#4a6a8a')
    grad.addColorStop(0.5, '#6a8aaa')
    grad.addColorStop(1, '#3a5a7a')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, W, H)
    // 极淡云带
    for (let y = 0; y < H; y++) {
      const band = Math.sin(y * 0.12 + 0.5) * 0.3
      ctx.fillStyle = `rgba(220,230,245,${Math.max(0, band) * 0.25})`
      ctx.fillRect(0, y, W, 1)
    }
  } else {
    // 岩石行星（月球型）：灰褐基底
    ctx.fillStyle = '#6a6660'
    ctx.fillRect(0, 0, W, H)
    // 陨石坑：深色圆点 + 边缘亮环
    for (let i = 0; i < 40; i++) {
      const x = Math.random() * W
      const y = Math.random() * H
      const r = 3 + Math.random() * 14
      const g = ctx.createRadialGradient(x, y, 0, x, y, r)
      g.addColorStop(0, 'rgba(30,28,26,0.6)')
      g.addColorStop(0.7, 'rgba(50,48,44,0.4)')
      g.addColorStop(0.85, 'rgba(120,116,110,0.5)')
      g.addColorStop(1, 'rgba(0,0,0,0)')
      ctx.fillStyle = g
      ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill()
    }
  }

  // ---------- 极冠（所有类型都加冰盖） ----------
  const polarH = type === 'gas' ? 6 : 14
  for (let i = 0; i < polarH; i++) {
    const a = (1 - i / polarH) * (type === 'gas' ? 0.35 : 0.55)
    ctx.fillStyle = `rgba(240,245,250,${a})`
    ctx.fillRect(0, i, W, 1)
    ctx.fillRect(0, H - 1 - i, W, 1)
  }

  const tex = new THREE.CanvasTexture(cv)
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping
  tex.anisotropy = 4
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

// 调色板：按分类名 hash 选色，保证每颗星独特且稳定
function pickPlanetColor(name, isMain) {
  let h = 0
  for (let i = 0; i < name.length; i++) h = ((h * 31) + name.charCodeAt(i)) | 0
  // 主星色相偏鲜艳（粉/青/紫/橙），远端星偏深沉
  const baseHue = Math.abs(h) % 360
  const hue = isMain ? (baseHue % 4) * 90 + (baseHue % 30) : (baseHue * 7) % 360
  const sat = isMain ? 0.72 : 0.62
  const light = isMain ? 0.55 : 0.48
  const core = new THREE.Color().setHSL(hue / 360, sat, light * 0.55)
  const rim = new THREE.Color().setHSL(hue / 360, Math.min(1, sat + 0.15), Math.min(0.85, light + 0.3))
  const ring = new THREE.Color().setHSL(((hue + 12) % 360) / 360, sat * 0.6, Math.min(0.9, light + 0.45))
  return { core, rim, ring }
}

// 大气层 fresnel shader（rim glow）
const ATMO_VS = `
varying vec3 vNormal;
varying vec3 vViewDir;
void main() {
  vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
  vNormal = normalize(normalMatrix * normal);
  vViewDir = normalize(-mvPos.xyz);
  gl_Position = projectionMatrix * mvPos;
}
`
const ATMO_FS = `
varying vec3 vNormal;
varying vec3 vViewDir;
uniform vec3 uColor;
uniform float uPower;
uniform float uIntensity;
void main() {
  float fres = pow(1.0 - max(dot(vNormal, vViewDir), 0.0), uPower);
  vec3 col = uColor * fres * uIntensity;
  gl_FragColor = vec4(col, fres);
}
`

function buildPlanets() {
  const groups = props.groups || []
  if (!groups.length) return

  const mainNames = props.initialRecent.slice(0, 3)
  const mainSet = new Set(mainNames)
  const main = mainNames.map((n) => groups.find((g) => g.name === n)).filter(Boolean)
  const others = groups.filter((g) => !mainSet.has(g.name))

  const mainPositions = [
    new THREE.Vector3(-7, 0.5, 0),
    new THREE.Vector3(0, 1, 5),
    new THREE.Vector3(7, -0.5, 0),
  ]
  main.slice(0, 3).forEach((g, i) => addPlanet(g, mainPositions[i], true))

  const outer = fibonacciSphere(others.length, 26)
  others.forEach((g, i) => addPlanet(g, outer[i], false))
}

function addPlanet(group, pos, isMain) {
  const g = new THREE.Group()
  g.position.copy(pos)
  // 随机轴向倾斜（不同星球"歪"得有差异）
  g.rotation.z = (Math.random() - 0.5) * 0.5
  g.rotation.x = (Math.random() - 0.5) * 0.25
  galaxyGroup.add(g)

  const radius = isMain
    ? 1.4 + Math.min(group.count, 200) / 220 * 0.55
    : 0.55 + Math.min(group.count, 80) / 160 * 0.5
  // 主星高面数（48×32），远端低面数（20×14）省顶点
  const segs = isMain ? [48, 32] : [20, 14]
  const palette = pickPlanetColor(group.name, isMain)
  const { core, rim, ring } = palette

  // 1. 星球本体：PBR 哑光材质（类地行星：高粗糙、低金属、几乎不自发光）
  //    真实感来自主光产生的明暗交界线 + 纹理本身的海洋/陆地对比，不是来自自发光
  let nameH = 0
  for (let i = 0; i < group.name.length; i++) nameH = ((nameH * 31) + group.name.charCodeAt(i)) | 0
  const texHue = (Math.abs(nameH) % 360) / 360
  const planetTex = makePlanetTexture(texHue, isMain)
  // bumpMap 用同一张贴图的灰度版模拟地形起伏
  const planetBump = planetTex
  const bodyMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    map: planetTex,
    bumpMap: planetBump,
    bumpScale: isMain ? 0.04 : 0.02,
    emissive: 0xffffff,
    emissiveMap: planetTex,
    emissiveIntensity: isMain ? 0.04 : 0.02,  // 几乎不自发光，只让极冠微微可见
    roughness: 0.88,
    metalness: 0.08,
  })
  const sphere = new THREE.Mesh(new THREE.SphereGeometry(radius, segs[0], segs[1]), bodyMat)
  g.add(sphere)

  // 2. 大气层：fresnel rim glow（BackSide + AdditiveBlending）——窄边光，真实大气边缘
  const atmoMat = new THREE.ShaderMaterial({
    uniforms: {
      uColor: { value: rim },
      uPower: { value: 3.2 },  // 更窄的边光
      uIntensity: { value: isMain ? 0.45 : 0.28 },  // 大幅降亮
    },
    vertexShader: ATMO_VS,
    fragmentShader: ATMO_FS,
    side: THREE.BackSide,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  const atmo = new THREE.Mesh(
    new THREE.SphereGeometry(radius * 1.06, segs[0], segs[1]),
    atmoMat,
  )
  g.add(atmo)

  // 3. 光晕 Sprite（极弱，只在主星背面有一点柔光）
  const halo = new THREE.Sprite(new THREE.SpriteMaterial({
    map: makeHaloTexture(),
    color: rim,
    transparent: true,
    opacity: isMain ? 0.14 : 0.06,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    fog: false,
  }))
  const haloScale = isMain ? radius * 3.5 : radius * 2.2
  halo.scale.set(haloScale, haloScale, 1)
  g.add(halo)

  // 4. 赤道环：部分星球有 2 道（主星 70% 概率双环），其余 1 道；颜色与 rim 同色
  const rings = []
  const ringMat = new THREE.MeshBasicMaterial({
    color: ring,
    transparent: true,
    opacity: isMain ? 0.18 : 0.10,
    side: THREE.DoubleSide,
    fog: false,
    depthWrite: false,
  })
  const ringR = radius * 1.55
  const ringTube = isMain ? 0.018 : 0.011
  const r1 = new THREE.Mesh(new THREE.TorusGeometry(ringR, ringTube, 8, 96), ringMat)
  r1.rotation.x = Math.PI / 2 + (isMain ? 0.22 : 0.18)
  g.add(r1); rings.push(r1)
  if (isMain && Math.random() < 0.7) {
    const r2 = new THREE.Mesh(new THREE.TorusGeometry(ringR * 1.08, ringTube * 0.7, 6, 80), ringMat)
    r2.rotation.x = Math.PI / 2 - 0.18
    r2.rotation.z = 0.4
    g.add(r2); rings.push(r2)
  }

  // 名称标签 3D 偏移（星球正上方）
  const nameOffset = new THREE.Vector3(0, radius + 0.9, 0)
  // 卡片 3D 偏移（fibonacci 球壳，半径比星球稍大）
  const cardRadius = radius * 1.85
  const cardOffsets = fibonacciSphere(Math.min(group.items.length, 80), cardRadius)

  // 5. 卫星：子分类（group.subs）→ 绕行星公转的小球
  //    每颗卫星挂在一个"轨道组"下（orbitGroup 绕自身 Y 轴转 = 公转），
  //    轨道组是行星 group 的子节点，所以卫星随行星移动/缩放
  const moons = []
  const subs = (group.subs || []).slice(0, MAX_MOONS)
  subs.forEach((s, i) => {
    const orbitR = radius * (1.85 + i * 0.46)
    const moonR = Math.max(0.09, Math.min(0.26, 0.1 + Math.min(s.count, 60) / 60 * 0.17))
    // 两层：tilt 定轨道面倾角，spin 绕自身 Y 轴转 = 公转
    // （不能把倾角与公转写在同一 group 上：卫星点在 X 轴上，绕 X 转不变，轨道面会歪掉）
    const tilt = new THREE.Group()
    tilt.rotation.x = (i % 2 ? 1 : -1) * (0.18 + (i % 3) * 0.22)
    tilt.rotation.z = (Math.random() - 0.5) * 0.35
    g.add(tilt)
    const spin = new THREE.Group()
    tilt.add(spin)

    const moonMat = new THREE.MeshStandardMaterial({
      color: core,
      emissive: rim,
      emissiveIntensity: 0.45,
      roughness: 0.55,
      metalness: 0.25,
    })
    const moonMesh = new THREE.Mesh(new THREE.SphereGeometry(moonR, 14, 10), moonMat)
    moonMesh.position.set(orbitR, 0, 0)
    spin.add(moonMesh)
    // 点击热区：卫星本体很小（0.09~0.26），直接 raycast 极难点中；
    // 套一个不可见的大球专门接命中（Three.js raycast 不理会 visible:false）
    const hitSphere = new THREE.Mesh(
      new THREE.SphereGeometry(Math.max(moonR * 2.4, 0.24), 8, 6),
      new THREE.MeshBasicMaterial({ visible: false }),
    )
    hitSphere.userData.moon = { planetName: group.name, subName: s.name }
    moonMesh.add(hitSphere)

    // 轨道线：细环挂 tilt 下（不随公转转），默认很淡，聚焦该行星时提亮
    const orbitLine = new THREE.Mesh(
      new THREE.TorusGeometry(orbitR, 0.006, 4, 72),
      new THREE.MeshBasicMaterial({
        color: ring, transparent: true, opacity: 0.16,
        side: THREE.DoubleSide, fog: false, depthWrite: false,
      }),
    )
    orbitLine.rotation.x = Math.PI / 2
    tilt.add(orbitLine)

    // 胶囊锚点：子分类的词条挂在这颗卫星自己身上（聚焦该行星时才渲染）
    // 卫星本体只有 0.09~0.26，胶囊球壳必须放大到 0.7 左右，投影到屏幕才读得清
    const subItems = (group.items || []).filter((it) => (it.sub || '未细分') === s.name)
    const moonCardOffsets = fibonacciSphere(MOON_CHIP_SLOTS, Math.max(moonR * 3.4, 0.72))

    moons.push({
      name: s.name,
      count: s.count,
      mesh: moonMesh,
      hitSphere,
      spin,
      orbitLine,
      orbitR,
      radius: moonR,
      items: subItems,
      cardOffsets: moonCardOffsets,
      // 公转：内圈快外圈慢（开普勒感），方向交替
      speed: reducedMotion ? 0 : (0.28 / (1 + i * 0.42)) * (i % 2 ? -1 : 1),
      phase: (i * 1.7) % (Math.PI * 2),
      baseEmissive: 0.45,
    })
  })

  planetObjs.push({
    name: group.name,
    count: group.count,
    items: group.items,
    threeGroup: g,
    dataGroup: group,
    mesh: sphere, halo, atmo, rings,
    originalPos: pos.clone(),
    targetPos: pos.clone(),
    baseRot: Math.random() * Math.PI * 2,
    spin: reducedMotion ? 0 : (isMain ? 0.06 : 0.04) * (Math.random() > 0.5 ? 1 : -1),
    isMain, radius,
    cardOffsets, cardRadius, nameOffset,
    moons,
    inSearch: false,
    // 聚焦强调：缩放与发光强度
    currentScale: 1,
    targetScale: 1,
    currentEmissive: isMain ? 0.55 : 0.32,
    baseEmissive: isMain ? 0.55 : 0.32,
    targetEmissive: isMain ? 0.55 : 0.32,
    // 聚焦态拖动旋转累加（独立于 baseRot/spin，保留用户拖到的角度）
    dragRotY: 0,
  })
}

function makeHaloTexture() {
  const size = 128
  const c = document.createElement('canvas')
  c.width = c.height = size
  const ctx = c.getContext('2d')
  const grad = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
  grad.addColorStop(0, 'rgba(255,255,255,0.9)')
  grad.addColorStop(0.35, 'rgba(255,255,255,0.35)')
  grad.addColorStop(1, 'rgba(255,255,255,0)')
  ctx.fillStyle = grad
  ctx.fillRect(0, 0, size, size)
  return new THREE.CanvasTexture(c)
}

// =============================================================
// 命中检测：点击星球 → 聚焦
// =============================================================
const raycaster = new THREE.Raycaster()
const mouseNDC = new THREE.Vector2()
function onCanvasClick(e) {
  const rect = renderer.domElement.getBoundingClientRect()
  mouseNDC.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
  mouseNDC.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
  raycaster.setFromCamera(mouseNDC, camera)
  // 行星本体 + 卫星热区一起参与命中，取最近的（卫星在外围，与行星重叠时以近者为准）
  const targets = []
  for (const p of planetObjs) {
    targets.push(p.mesh)
    for (const m of p.moons) targets.push(m.hitSphere)
  }
  const hits = raycaster.intersectObjects(targets, false)
  if (!hits.length) return
  const hitObj = hits[0].object
  // 命中卫星 → 聚焦到该子分类（保留行星聚焦，相机不动）
  if (hitObj.userData && hitObj.userData.moon) {
    const { planetName, subName } = hitObj.userData.moon
    const mIdx = planetObjs.findIndex((p) => p.name === planetName)
    if (mIdx < 0) return
    if (focusedIdx !== mIdx) focusPlanet(mIdx)
    focusSub(subName)
    return
  }
  const idx = planetObjs.findIndex((p) => p.mesh === hitObj)
  if (idx < 0) return
  focusPlanet(idx)
}

// 聚焦子分类：只把胶囊过滤到该子分类；相机仍锁定行星（卫星在公转，追它会晃）
function focusSub(subName) {
  focusedSub.value = (focusedSub.value === subName) ? '' : subName
  // 聚焦子分类：命中卫星提亮，其余卫星压暗
  if (focusedIdx >= 0 && planetObjs[focusedIdx]) {
    for (const m of planetObjs[focusedIdx].moons) {
      const on = m.name === focusedSub.value
      m.mesh.material.emissiveIntensity = on ? 1.25 : m.baseEmissive
      m.orbitLine.material.opacity = on ? 0.55 : 0.16
    }
  }
  rebuildCardLayer()
  const pn = focusedIdx >= 0 && planetObjs[focusedIdx] ? planetObjs[focusedIdx].name : ''
  emit('focus', focusedSub.value ? `${pn} › ${focusedSub.value}` : pn)
}

// =============================================================
// 交互：拖动只旋转 galaxyGroup；滚轮缩放；点击聚焦
// =============================================================
function onPointerDown(e) {
  // HUD 按钮（自转/全宇宙）不进入拖动，否则点按钮会被当成起拖
  if (e.target && e.target.closest && e.target.closest('.galaxy-hud')) return
  pointerStartOnCanvas = (!!renderer && e.target === renderer.domElement)
  dragging = true
  dragMoved = false
  lastX = e.clientX
  lastY = e.clientY
}
function onPointerMove(e) {
  if (!dragging) return
  const dx = e.clientX - lastX
  const dy = e.clientY - lastY
  if (Math.abs(dx) + Math.abs(dy) > 6) dragMoved = true
  lastX = e.clientX
  lastY = e.clientY
  if (focusedIdx >= 0) {
    // 聚焦态：拖动只旋转聚焦星球本身（胶囊通过 cosT/sinT 跟着转）
    const fp = planetObjs[focusedIdx]
    if (fp) fp.dragRotY += dx * 0.01
  } else {
    // 概览态：旋转整个 galaxy，同时记录松手后的惯性速度
    const vy = dx * 0.0045
    const vx = dy * 0.0045
    goalRot.y += vy
    goalRot.x += vx
    goalRot.x = Math.max(-1.2, Math.min(1.2, goalRot.x))
    dragVelY = vy
    dragVelX = vx
  }
}
function onPointerUp(e) {
  if (!dragging) return
  dragging = false
  const wasDrag = dragMoved
  // 只有「起拖点在 canvas 上 + 没移动」才算点击星球；从胶囊/标签上抬起交给它们自己的 click
  if (!wasDrag && pointerStartOnCanvas) onCanvasClick(e)
  if (wasDrag) {
    // 吞掉拖动结束后的 click，防止误加词条 / 误聚焦
    suppressClick = true
    setTimeout(() => { suppressClick = false }, 0)
  }
  pointerStartOnCanvas = false
}

// 捕获阶段拦截：拖动过就不让 click 冒泡到胶囊/标签
function onClickCapture(e) {
  if (suppressClick) {
    e.stopPropagation()
    e.preventDefault()
  }
}
function onWheel(e) {
  e.preventDefault()
  if (focusedIdx >= 0) {
    // 聚焦态专属区间 [FOCUS_MIN_DISTANCE, FOCUS_EXIT_DISTANCE]；超过上限自动退聚焦
    camDist *= (1 + (e.deltaY > 0 ? 0.08 : -0.08))
    if (camDist > FOCUS_EXIT_DISTANCE) {
      backToOverview()
      return
    }
    camDist = Math.max(FOCUS_MIN_DISTANCE, camDist)
    cameraTargetPos.copy(focusedPlanetPos).addScaledVector(cameraOffsetDir, camDist)
  } else {
    camDist *= (1 + (e.deltaY > 0 ? 0.08 : -0.08))
    camDist = Math.max(14, Math.min(75, camDist))
    cameraTargetPos.copy(BASE_DIR).multiplyScalar(camDist)
  }
}

function focusPlanet(idx) {
  if (idx < 0 || idx >= planetObjs.length) return
  focusedIdx = idx
  const p = planetObjs[idx]
  if (!p) return

  // 1. 退出搜索态（如有）：把其它星平滑回 originalPos
  if (inSearchMode.value) {
    inSearchMode.value = false
    for (const q of planetObjs) {
      if (q === p) continue
      q.targetPos.copy(q.originalPos)
      q.mesh.visible = true
      q.halo.visible = true
      q.halo.material.opacity = q.isMain ? 0.55 : 0.28
      q.inSearch = false
      q.targetScale = 1
      q.targetEmissive = q.baseEmissive
    }
    goalRot.x = 0
    goalRot.y = 0
  }

  // 2. 锁存聚焦星当前世界坐标（给相机用），并把 lerp 冻结在当前本地坐标（防漂）
  p.threeGroup.getWorldPosition(focusedPlanetPos)
  p.targetPos.copy(p.threeGroup.position)  // 注意：本地坐标，不是世界坐标
  p.dragRotY = 0  // 重新聚焦时清掉上次的拖动角度

  // 3. 把 galaxyGroup 旋转 snap 到 goalRot（停止之前的 lerp 残留，否则聚焦态下背景会一直微动）
  galaxyGroup.rotation.set(goalRot.x, goalRot.y, galaxyGroup.rotation.z)

  // 4. 锁存相机方向（从星球指向当前相机），让相机在同方向上 dolly 到 FOCUS_DISTANCE
  cameraOffsetDir.subVectors(camera.position, focusedPlanetPos)
  if (cameraOffsetDir.lengthSq() < 0.0001) cameraOffsetDir.copy(BASE_DIR)
  cameraOffsetDir.normalize()
  camDist = FOCUS_DISTANCE
  cameraTargetPos.copy(focusedPlanetPos).addScaledVector(cameraOffsetDir, camDist)
  cameraTargetLookAt.copy(focusedPlanetPos)

  focusedName.value = p.name
  focusedSub.value = ''  // 换行星时清掉上次的"子分类聚焦"
  // 4. 缩放与发光：聚焦星放大变主角，其余星退到背景（0.55 + 暗）
  planetObjs.forEach((q) => {
    q.targetScale = (q === p) ? FOCUS_SCALE : 0.55
    q.baseEmissive = q.isMain ? 0.55 : 0.32
    q.targetEmissive = (q === p) ? (q.baseEmissive * 1.4) : (q.baseEmissive * 0.35)
  })
  rebuildCardLayer()
  emit('focus', p.name)
}

function backToOverview() {
  focusedIdx = -1
  goalRot.x = 0
  goalRot.y = 0
  focusedName.value = ''
  focusedSub.value = ''
  // 相机回概览位（tick 中 lerp 平滑过渡）
  camDist = 32
  cameraTargetPos.copy(BASE_DIR).multiplyScalar(camDist)
  cameraTargetLookAt.set(0, 0, 0)
  planetObjs.forEach((q) => {
    q.targetPos.copy(q.originalPos)
    q.targetScale = 1
    q.targetEmissive = q.baseEmissive
  })
  rebuildCardLayer()
  emit('focus', '')
}

// =============================================================
// 搜索模式：匹配星球弧线入场，未匹配退场
// =============================================================
const SEARCH_ARC_SPREAD = 16
const SEARCH_ARC_Z = -2

function applySearchMode(incremental) {
  const q = (props.searchQuery || '').trim()
  // 搜索态与聚焦互斥：任何搜索变化（输入或清空）都先退出聚焦，避免相机还盯着冻结点
  if (focusedIdx >= 0) backToOverview()
  inSearchMode.value = !!q

  if (!q) {
    for (const p of planetObjs) {
      p.targetPos.copy(p.originalPos)
      p.mesh.visible = true
      p.halo.visible = true
      p.halo.material.opacity = p.isMain ? 0.55 : 0.28
      p.inSearch = false
      p.targetScale = 1
      p.targetEmissive = p.baseEmissive
    }
    goalRot.x = 0
    goalRot.y = 0
    focusedName.value = ''
    rebuildCardLayer()
    return
  }

  const matchingNames = new Set((props.groups || []).map((g) => g.name))
  const matching = planetObjs.filter((p) => matchingNames.has(p.name))
  const nonMatching = planetObjs.filter((p) => !matchingNames.has(p.name))

  const n = matching.length
  for (let i = 0; i < n; i++) {
    const t = n > 1 ? (i / (n - 1)) * 2 - 1 : 0
    matching[i].targetPos.set(t * SEARCH_ARC_SPREAD, Math.sin(i * 1.3) * 1.5, SEARCH_ARC_Z)
    matching[i].halo.material.opacity = 0.85
    matching[i].inSearch = true
    matching[i].mesh.visible = true
    matching[i].halo.visible = true
    matching[i].targetScale = 1.05
    matching[i].targetEmissive = matching[i].baseEmissive * 1.25
  }
  for (const p of nonMatching) {
    p.targetPos.set(0, -500, 0)
    p.mesh.visible = false
    p.halo.visible = false
    p.inSearch = false
  }

  goalRot.x = 0
  goalRot.y = 0
  camDist = Math.min(75, Math.max(28, n * 1.8 + 18))
  focusedName.value = ''
  rebuildCardLayer()
}

// =============================================================
// 卡片层（DOM 投影：每帧更新位置 + front-facing 淡出）
// =============================================================
const cardEls = ref([])         // 当前活跃的胶囊卡片
const planetLabelEls = ref([])   // 当前活跃的星球名称标签
const moonLabelEls = ref([])     // 当前活跃的卫星（子分类）标签
const MAX_CARDS_TOTAL = 140

function rebuildCardLayer() {
  const layer = layerRef.value
  if (!layer) return
  layer.innerHTML = ''
  cardEls.value = []
  planetLabelEls.value = []
  moonLabelEls.value = []

  const matchingNames = inSearchMode.value
    ? new Set((props.groups || []).map((g) => g.name))
    : null

  // 1. 名称标签：所有可见星球都生成（搜索态仅匹配）
  const labelSources = planetObjs.filter((p) => {
    if (inSearchMode.value) return matchingNames.has(p.name)
    return true
  })
  for (const p of labelSources) {
    const div = document.createElement('div')
    div.className = 'g-planet-label'
    if (focusedIdx >= 0 && planetObjs[focusedIdx] === p) div.classList.add('focused')
    div.textContent = `${p.name} · ${p.count}`
    div.title = `点击聚焦「${p.name}」`
    div.addEventListener('click', (e) => {
      e.stopPropagation()
      const idx = planetObjs.indexOf(p)
      if (idx >= 0) focusPlanet(idx)
    })
    layer.appendChild(div)
    planetLabelEls.value.push({ el: div, planet: p, offset: p.nameOffset })
  }

  // 1b. 卫星（子分类）标签：只在聚焦该行星时出现（概览态卫星太小，标签会糊成一团）
  if (focusedIdx >= 0) {
    const fp = planetObjs[focusedIdx]
    for (const m of fp.moons) {
      const div = document.createElement('div')
      div.className = 'g-moon-label'
      if (focusedSub.value === m.name) div.classList.add('active')
      div.textContent = `${m.name} · ${m.count}`
      div.title = `点击只显示「${m.name}」的词条`
      div.addEventListener('click', (e) => {
        e.stopPropagation()
        focusSub(m.name)
      })
      layer.appendChild(div)
      moonLabelEls.value.push({ el: div, moon: m, planet: fp })
    }
  }

  // 2. 词条胶囊
  //    搜索态  = 所有匹配星球各取少量
  //    聚焦态  = 行星身上放"总览"，每颗卫星身上挂它自己子分类的词条
  //              子分类聚焦（点了卫星标签）时只展开那一颗卫星
  //
  // 先算卫星要用掉哪些词条，行星总览里排除掉，避免同一个词同时出现在行星和卫星上
  const moonPlans = []
  const usedByMoons = new Set()
  if (focusedIdx >= 0) {
    const fp = planetObjs[focusedIdx]
    for (const m of fp.moons) {
      if (!m.items || !m.items.length) continue
      if (focusedSub.value && focusedSub.value !== m.name) continue
      const remain = MAX_CARDS_TOTAL - usedByMoons.size
      if (remain <= 0) break
      const take = Math.min(m.cardOffsets.length, m.items.length, remain)
      if (take <= 0) continue
      moonPlans.push({ moon: m, planet: fp, items: m.items.slice(0, take) })
      for (let i = 0; i < take; i++) if (m.items[i].key) usedByMoons.add(m.items[i].key)
    }
  }

  let chipSources = []
  let perPlanet = 0
  if (inSearchMode.value) {
    chipSources = planetObjs.filter((p) => matchingNames.has(p.name))
    perPlanet = Math.max(8, Math.floor(60 / Math.max(1, chipSources.length)))
  } else if (focusedIdx >= 0) {
    chipSources = [planetObjs[focusedIdx]]
    perPlanet = 999  // 聚焦态全量显示词条，像星链一样密集
  }

  let totalBudget = MAX_CARDS_TOTAL
  for (const p of chipSources) {
    const group = (props.groups || []).find((g) => g.name === p.name)
    if (!group) continue
    const remain = totalBudget - cardEls.value.length
    if (remain <= 0) break
    // 子分类聚焦：胶囊只取该子分类的词条
    let pool = focusedSub.value
      ? group.items.filter((it) => it.sub === focusedSub.value)
      : group.items
    if (usedByMoons.size) pool = pool.filter((it) => !it.key || !usedByMoons.has(it.key))
    const take = Math.min(perPlanet, pool.length, remain)
    const items = pool.slice(0, take)
    for (let i = 0; i < items.length; i++) {
      // 定点数 ≠ 胶囊数时按整数抽样，保证在球壳上均匀铺开
      // （直接 i % len 会只取到 fibonacci 序列的头部，全挤在北极）
      const offsetIdx = Math.floor(i * p.cardOffsets.length / Math.max(1, items.length))
      cardEls.value.push({
        el: makeChip(items[i], p),
        basePos: p.cardOffsets[offsetIdx].clone(),
        planet: p,
      })
    }
  }

  // 2b. 卫星胶囊后 append：卫星小，胶囊必须盖在行星胶囊之上才不被压住
  for (const plan of moonPlans) {
    for (let i = 0; i < plan.items.length; i++) {
      cardEls.value.push({
        el: makeChip(plan.items[i], plan.planet, plan.moon),
        basePos: plan.moon.cardOffsets[i].clone(),
        planet: plan.planet,
        moon: plan.moon,
      })
    }
  }
}

// 单个词条胶囊 DOM（行星 / 卫星共用）
function makeChip(it, p, moon) {
  const div = document.createElement('div')
  div.className = 'g-chip'
  if (moon) div.classList.add('moon-chip')
  if (inSearchMode.value) div.classList.add('matched')
  if (it.hot) div.classList.add('hot')
  if (it.neg) div.classList.add('neg')
  // 用父组件注入的完整 key（group|sub|zh|en 四段）判定选中：
  // 此处若自己拼三段 `${p.name}|${it.zh}|${it.en}` 会与 selectedSet 的四段格式对不上，高亮永不命中
  if (props.selectedSet && it.key && props.selectedSet.has(it.key)) div.classList.add('selected')

  const zh = document.createElement('div')
  zh.className = 'g-chip-zh'
  zh.textContent = it.zh || ''
  div.appendChild(zh)
  if (it.en) {
    const en = document.createElement('div')
    en.className = 'g-chip-en'
    en.textContent = it.en
    div.appendChild(en)
  }
  div.addEventListener('click', (e) => {
    e.stopPropagation()
    const rect = div.getBoundingClientRect()
    emit('add', { ...it, _group: p.name }, rect)
  })
  const layer = layerRef.value
  if (layer) layer.appendChild(div)
  return div
}

function forceCardUpdate() { rebuildCardLayer() }

// =============================================================
// 渲染循环
// =============================================================
let lastT = 0
let _frames = 0
function tick(now) {
  if (disposed) return
  _frames++
  const t = now * 0.001
  const dt = Math.min(0.1, t - lastT || 0)
  lastT = t

  // 1. 星球自转 + 位置 + 缩放/emissive 缓动
  const k = 1 - Math.pow(0.001, dt)
  for (const p of planetObjs) {
    // 自转 = 基础相位 + 时间×自转速度 + 聚焦态用户拖动累加
    if (p.spin || p.dragRotY) p.mesh.rotation.y = p.baseRot + t * p.spin + p.dragRotY
    p.threeGroup.position.lerp(p.targetPos, k)
    // 缩放与发光强度缓动
    p.currentScale += (p.targetScale - p.currentScale) * k
    p.currentEmissive += (p.targetEmissive - p.currentEmissive) * k
    p.threeGroup.scale.setScalar(p.currentScale)
    p.mesh.material.emissiveIntensity = p.currentEmissive
    // 卫星公转（内圈快外圈慢，方向交替）
    if (p.moons.length) {
      for (const m of p.moons) {
        if (m.speed) m.spin.rotation.y = m.phase + t * m.speed
      }
    }
  }

  // 1.5 松手惯性（概览态下，指针抬起后星系继续按上次角速度滑一段再衰减）
  if (!dragging && focusedIdx < 0 && (Math.abs(dragVelY) > 0.0001 || Math.abs(dragVelX) > 0.0001)) {
    goalRot.y += dragVelY
    goalRot.x += dragVelX
    goalRot.x = Math.max(-1.2, Math.min(1.2, goalRot.x))
    const damp = Math.pow(0.06, dt)  // ~每 1/60s 衰减到 6%
    dragVelY *= damp
    dragVelX *= damp
  }

  // 2. 自转开关（聚焦态下整星不动，只有聚焦星自转；禁止 galaxy 自转避免背景乱转）
  if (autoRotateOn.value && focusedIdx < 0) goalRot.y += dt * 0.05

  // 3. galaxyGroup 旋转缓动（聚焦态下不主动修改 goalRot，但用户可能先拖了再聚焦，
  //    残留的 goalRot 仍会 lerp 到 galaxyGroup.rotation 上，对背景是 OK 的）
  const kr = 1 - Math.pow(0.002, dt)
  galaxyGroup.rotation.y += (goalRot.y - galaxyGroup.rotation.y) * kr
  galaxyGroup.rotation.x += (goalRot.x - galaxyGroup.rotation.x) * kr

  // 4. 相机平滑追踪到 target（聚焦态自动锁在 fixed 展台；非聚焦态用 BASE_DIR*camDist）
  const kcam = 1 - Math.pow(0.0015, dt)
  camera.position.lerp(cameraTargetPos, kcam)
  cameraLookAtPoint.lerp(cameraTargetLookAt, kcam)
  camera.lookAt(cameraLookAtPoint)

  // 星场闪烁时间
  if (starPoints) starPoints.material.uniforms.uTime.value = t

  // 渲染（后处理管线优先；reduced-motion 直接 render）
  if (composer) composer.render()
  else renderer.render(scene, camera)

  // 5. 投影标签 + 胶囊到屏幕
  const w = containerRef.value.clientWidth
  const h = containerRef.value.clientHeight
  const gq = galaxyGroup.quaternion
  const isFocused = focusedIdx >= 0
  const focusedPlanet = isFocused ? planetObjs[focusedIdx] : null

  // 5a. 名称标签：planet 在前半球（z<camZ）则显示；聚焦星全亮，其余淡 0.65
  for (let i = 0; i < planetLabelEls.value.length; i++) {
    const L = planetLabelEls.value[i]
    const p = L.planet
    p.threeGroup.getWorldPosition(_wp)
    // 标签在 planet 正上方（已在 planet 局部系），加 planet 位置得世界
    _off.copy(L.offset).applyQuaternion(gq).add(_wp)
    _off.project(camera)
    let opacity = 0
    let px = 0, py = 0
    if (_off.z >= -1 && _off.z <= 1) {
      // 在视锥内
      px = (_off.x * 0.5 + 0.5) * w
      py = (-_off.y * 0.5 + 0.5) * h
      opacity = isFocused
        ? (p === focusedPlanet ? 1.0 : 0.55)
        : 0.85
    }
    writeStyle(L.el, px, py, opacity)
  }

  // 5a-2. 卫星（子分类）标签：跟随卫星世界坐标，始终浮在卫星正上方
  for (let i = 0; i < moonLabelEls.value.length; i++) {
    const L = moonLabelEls.value[i]
    L.moon.mesh.getWorldPosition(_wp)
    _off.set(0, L.moon.radius + 0.42, 0).add(_wp)
    _off.project(camera)
    let opacity = 0
    let px = 0, py = 0
    if (_off.z >= -1 && _off.z <= 1) {
      px = (_off.x * 0.5 + 0.5) * w
      py = (-_off.y * 0.5 + 0.5) * h
      opacity = focusedSub.value ? (focusedSub.value === L.moon.name ? 1 : 0.42) : 0.85
    }
    writeStyle(L.el, px, py, opacity)
  }

  // 5b. 胶囊：front-facing 决定亮度
  //   - 聚焦星：锚点投影→方向角→沿星球外围分布（leader lines 标注法），引线连回锚点
  //   - 非聚焦：仅 front-facing 胶囊可见（背面隐藏，避免信息过载）
  // 第一遍：算所有胶囊的锚点投影 + facing
  const focusedAnchors = []  // 聚焦星胶囊的锚点信息（用于第二遍圆周避让）
  for (let i = 0; i < cardEls.value.length; i++) {
    const c = cardEls.value[i]
    const p = c.planet
    let facing = 1
    let anchorX = 0, anchorY = 0
    if (c.moon) {
      c.moon.mesh.getWorldPosition(_wp)
      _off.copy(c.basePos).multiplyScalar(p.threeGroup.scale.x)
      _ctp.subVectors(camera.position, _wp)
      const ctpLen = Math.hypot(_ctp.x, _ctp.y, _ctp.z) || 1
      const offLen = Math.hypot(_off.x, _off.y, _off.z) || 1
      facing = (_off.x * _ctp.x + _off.y * _ctp.y + _off.z * _ctp.z) / (offLen * ctpLen)
      _off.add(_wp)
      _off.project(camera)
      if (_off.z >= -1 && _off.z <= 1) {
        anchorX = (_off.x * 0.5 + 0.5) * w
        anchorY = (-_off.y * 0.5 + 0.5) * h
      }
    } else {
      const cosT = Math.cos(p.mesh.rotation.y)
      const sinT = Math.sin(p.mesh.rotation.y)
      _off.set(
        c.basePos.x * cosT + c.basePos.z * sinT,
        c.basePos.y,
        -c.basePos.x * sinT + c.basePos.z * cosT,
      )
      _off.applyQuaternion(gq)
      p.threeGroup.getWorldPosition(_wp)
      _ctp.subVectors(camera.position, _wp)
      const ctpLen = Math.hypot(_ctp.x, _ctp.y, _ctp.z) || 1
      const offLen = Math.hypot(_off.x, _off.y, _off.z) || 1
      facing = (_off.x * _ctp.x + _off.y * _ctp.y + _off.z * _ctp.z) / (offLen * ctpLen)
      _off.add(_wp)
      _off.project(camera)
      if (_off.z >= -1 && _off.z <= 1) {
        anchorX = (_off.x * 0.5 + 0.5) * w
        anchorY = (-_off.y * 0.5 + 0.5) * h
      }
    }
    c._anchorX = anchorX
    c._anchorY = anchorY
    c._facing = facing
    // 聚焦星所有可见侧胶囊都进入 leader lines 队列（按 name 比较，避免对象引用不等）
    if (focusedPlanet && p.name === focusedPlanet.name && facing > 0) {
      focusedAnchors.push(c)
    }
  }

  // 聚焦星星球中心屏幕坐标 + 屏幕半径
  let fCenterX = w / 2, fCenterY = h / 2, fScreenR = 100
  if (focusedPlanet) {
    focusedPlanet.threeGroup.getWorldPosition(_wp)
    _wp.project(camera)
    fCenterX = (_wp.x * 0.5 + 0.5) * w
    fCenterY = (-_wp.y * 0.5 + 0.5) * h
    // 屏幕半径 = 星球世界半径 × 相机距离换算（近似：用 mesh 包围球投影）
    const r = focusedPlanet.radius || 1.5
    const dist = camera.position.distanceTo(_wp)
    const fovRad = Math.PI / 180 * camera.fov
    fScreenR = (r * h / 2) / (dist * Math.tan(fovRad / 2))
  }

  // 第二遍：按方向角排序聚焦星胶囊，沿圆周均匀分布（leader lines 标注法）
  if (focusedAnchors.length && focusedPlanet) {
    const OFFSET = 130  // 胶囊离星球边缘的距离（增大避免重叠）
    focusedAnchors.forEach((c) => {
      const dx = c._anchorX - fCenterX
      const dy = c._anchorY - fCenterY
      c._angle = Math.atan2(dy, dx)
    })
    focusedAnchors.sort((a, b) => a._angle - b._angle)
    // 最小弧长间隔（像素）：胶囊约 140px 宽，留 40px 间隙
    const minArc = 100
    const ringR = fScreenR + OFFSET
    // 遍历推开重叠
    for (let iter = 0; iter < 3; iter++) {
      for (let i = 0; i < focusedAnchors.length; i++) {
        const a = focusedAnchors[i]
        const b = focusedAnchors[(i + 1) % focusedAnchors.length]
        let da = b._angle - a._angle
        if (da < 0) da += Math.PI * 2
        const arc = da * ringR
        if (arc < minArc) {
          const push = (minArc - arc) / ringR / 2
          a._angle -= push
          b._angle += push
        }
      }
    }
    // 最终胶囊位置
    for (const c of focusedAnchors) {
      c._chipX = fCenterX + Math.cos(c._angle) * ringR
      c._chipY = fCenterY + Math.sin(c._angle) * ringR
    }
  }

  // 第三遍：定位胶囊（Starlink 式：小点贴星球表面，背面隐藏，不画引线）
  const linesSvg = linesRef.value
  if (linesSvg) linesSvg.innerHTML = ''
  for (let i = 0; i < cardEls.value.length; i++) {
    const c = cardEls.value[i]
    const p = c.planet
    const facing = c._facing
    let opacity = 0
    let px = c._anchorX, py = c._anchorY

    if (focusedPlanet && p.name === focusedPlanet.name) {
      // 聚焦星：正面可见（facing>0），背面隐藏
      opacity = facing > 0 ? Math.min(1, 0.4 + facing * 0.6) : 0
    } else if (inSearchMode.value) {
      opacity = facing > 0.05 ? Math.min(1, 0.5 + facing * 0.8) : 0
    } else {
      opacity = facing > 0.15 ? Math.min(1, 0.5 + (facing - 0.15) * 0.9) : 0
    }
    const clickable = opacity > 0.55
    writeStyle(c.el, px, py, opacity, clickable)
  }

  rafId = requestAnimationFrame(tick)
}

// 仅在 transform/opacity/pointer-events 变化时写 style（每帧最多 3 个属性 / 卡片）
function writeStyle(el, x, y, opacity, clickable) {
  const last = _lastCard.get(el)
  if (!last || last.x !== x || last.y !== y) {
    el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0) translate(-50%, -50%)`
  }
  const op = opacity < 0.02 ? 0 : (opacity > 0.98 ? 1 : Number(opacity.toFixed(2)))
  if (!last || last.op !== op) el.style.opacity = op
  const pe = clickable ? 'auto' : 'none'
  if (!last || last.pe !== pe) el.style.pointerEvents = pe
  _lastCard.set(el, { x, y, op, pe })
}

// =============================================================
// Resize & Dispose
// =============================================================
function onResize() {
  if (!containerRef.value || !renderer || !camera) return
  const w = containerRef.value.clientWidth
  const h = containerRef.value.clientHeight
  renderer.setSize(w, h, false)
  camera.aspect = w / h
  camera.updateProjectionMatrix()
  if (composer) composer.setSize(w, h)
  if (starPoints) starPoints.material.uniforms.uPixelRatio.value = renderer.getPixelRatio()
}

function dispose() {
  disposed = true
  if (rafId) cancelAnimationFrame(rafId)
  if (resizeObs) resizeObs.disconnect()
  if (containerRef.value) {
    containerRef.value.removeEventListener('pointerdown', onPointerDown)
    containerRef.value.removeEventListener('click', onClickCapture, true)
    containerRef.value.removeEventListener('wheel', onWheel)
    containerRef.value.removeEventListener('dblclick', backToOverview)
  }
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  scene && scene.traverse((o) => {
    if (o.geometry) o.geometry.dispose()
    if (o.material) {
      const mats = Array.isArray(o.material) ? o.material : [o.material]
      mats.forEach((m) => {
        if (m.map) m.map.dispose()
        m.dispose()
      })
    }
  })
  if (composer) {
    composer.passes.forEach((p) => p.dispose && p.dispose())
    composer.dispose()
    composer = null
  }
  if (renderer) renderer.dispose()
  galaxyGroup = null
  planetObjs = []
  starPoints = null
  nebulaSprites = []
  cardEls.value = []
  planetLabelEls.value = []
}

defineExpose({
  backToOverview,
  focusPlanet,
  planetCount: computed(() => planetObjs.length),
  focusedIndex: computed(() => focusedIdx),
  galaxyRotation: computed(() => ({ x: galaxyGroup ? galaxyGroup.rotation.x : 0, y: galaxyGroup ? galaxyGroup.rotation.y : 0 })),
  cameraPos: computed(() => ({ x: camera ? camera.position.x : 0, y: camera ? camera.position.y : 0, z: camera ? camera.position.z : 0 })),
})
</script>

<template>
  <div ref="containerRef" class="galaxy-container">
    <canvas ref="canvasRef" class="galaxy-canvas" />
    <svg ref="linesRef" class="galaxy-lines"></svg>
    <div ref="layerRef" class="galaxy-cards" />
    <div class="galaxy-hud">
      <div class="hud-tip">
        <span v-if="inSearchMode && props.searchQuery">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/></svg>
          「{{ props.searchQuery }}」匹配 {{ planetObjs.filter(p => p.inSearch).length }} 颗星球 · 拖动旋转 · 点击聚焦
        </span>
        <span v-else-if="focusedName">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="7"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/></svg>
          已聚焦「{{ focusedName }}」· 拖动旋转这颗星球 · 滚轮放大贴近 / 缩小退出聚焦
        </span>
        <span v-else>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="3"/><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(-20 12 12)"/><ellipse cx="12" cy="12" rx="10" ry="4" transform="rotate(30 12 12)"/></svg>
          拖动转动星系 · 滚轮缩放 · 点击星球或点名称聚焦 · 双击空白回全宇宙
        </span>
      </div>
      <div class="hud-actions">
        <button
          class="hud-btn hud-stargate"
          :class="{ busy: stargateBusy }"
          title="随机灵感：飞到一颗星球，自动抓 3 个词条进组合台"
          @click="stargate"
        >
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 8v8M8 12h8"/></svg>
          灵感星门
        </button>
        <button
          class="hud-btn" :class="{ on: autoRotateOn }"
          :title="autoRotateOn ? '关闭自转' : '开启自转'"
          @click="toggleAutoRotate"
        >
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 3v4h-4"/></svg>
          自转
        </button>
        <button v-if="focusedName || inSearchMode" class="hud-btn" @click="backToOverview">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>
          全宇宙
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.galaxy-container {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 520px;
  border-radius: 14px;
  overflow: hidden;
  background:
    radial-gradient(ellipse at 25% 15%, rgba(106, 77, 255, 0.22), transparent 55%),
    radial-gradient(ellipse at 75% 85%, rgba(45, 212, 255, 0.14), transparent 55%),
    radial-gradient(ellipse at 60% 40%, rgba(255, 93, 168, 0.10), transparent 60%),
    #04050c;
  isolation: isolate;
}
.galaxy-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  display: block;
  cursor: grab;
}
.galaxy-canvas:active { cursor: grabbing; }
.galaxy-lines {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 1;
}
.galaxy-cards {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
  z-index: 2;
}
.galaxy-hud {
  position: absolute;
  left: 14px;
  bottom: 14px;
  right: 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  pointer-events: none;
  z-index: 10;
}
.hud-tip {
  pointer-events: auto;
  background: rgba(10, 12, 22, 0.55);
  backdrop-filter: blur(14px) saturate(140%);
  border: 1px solid rgba(255, 255, 255, 0.08);
  color: rgba(255, 255, 255, 0.78);
  font-size: 12px;
  padding: 6px 12px;
  border-radius: 999px;
}

/* 星球名称标签（每颗星 1 个，固定在星球正上方） */
:global(.g-planet-label) {
  position: absolute;
  top: 0;
  left: 0;
  pointer-events: auto !important;
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 0;
  color: rgba(240, 240, 250, 0.85);
  font-size: 11px;
  font-weight: 400;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.8);
  transition: color .15s;
  will-change: transform, opacity;
}
:global(.g-planet-label:hover) {
  color: rgba(240, 240, 250, 1);
}
:global(.g-planet-label.focused) {
  color: rgba(240, 240, 250, 1);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 1.5px;
}

/* 卫星（子分类）标签：聚焦行星后跟随卫星投影，虚线边以区别于行星标签。
   z-index 高于胶囊：卫星一直在公转，标签若被胶囊压住就永远点不到 */
::global(.g-moon-label) {
  position: absolute;
  top: 0;
  left: 0;
  pointer-events: auto !important;
  z-index: 3;
  background: transparent;
  border: none;
  border-radius: 0;
  padding: 0;
  color: rgba(240, 240, 250, 0.6);
  font-size: 10px;
  font-weight: 400;
  letter-spacing: 1px;
  text-transform: uppercase;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.8);
  transition: color .15s;
  will-change: transform, opacity;
}
::global(.g-moon-label:hover) {
  color: rgba(240, 240, 250, 0.95);
}
::global(.g-moon-label.active) {
  color: rgba(240, 240, 250, 1);
  font-weight: 700;
}

/* 词条胶囊：直接显示中英文，深色毛玻璃，SpaceX 幽灵风 */
:global(.g-chip) {
  position: absolute;
  top: 0;
  left: 0;
  pointer-events: none;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(10, 12, 24, 0.72);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  border: 1px solid rgba(240, 240, 250, 0.22);
  color: rgba(240, 240, 250, 0.92);
  font-size: 11px;
  line-height: 1.35;
  white-space: nowrap;
  cursor: pointer;
  user-select: none;
  will-change: transform, opacity;
  transition: background .15s, border-color .15s;
}
:global(.g-chip .g-chip-zh),
:global(.g-chip .g-chip-en) { display: block; }
:global(.g-chip:hover) {
  background: rgba(30, 34, 54, 0.85);
  border-color: rgba(240, 240, 250, 0.45);
}
:global(.g-chip.selected) { border-color: rgba(255, 215, 90, 0.7); background: rgba(40, 30, 10, 0.85); }
:global(.g-chip.hot) { border-color: rgba(255, 77, 141, 0.55); }
:global(.g-chip.neg) { border-color: rgba(255, 159, 90, 0.45); color: rgba(255, 200, 170, 0.92); }
:global(.g-chip-zh) { font-weight: 700; }
:global(.g-chip-en) { font-size: 10px; opacity: 0.7; margin-top: 1px; }

/* 搜索态高亮 */
:global(.g-chip.matched) {
  border-color: rgba(255, 215, 90, 0.7);
  background: rgba(50, 40, 10, 0.85);
}

/* HUD 操作按钮 */
.hud-actions { display: flex; gap: 6px; pointer-events: auto; }
.hud-btn {
  background: rgba(10, 12, 22, 0.55);
  backdrop-filter: blur(14px) saturate(140%);
  border: 1px solid rgba(255, 255, 255, 0.10);
  color: rgba(255, 255, 255, 0.78);
  font-size: 12px;
  padding: 6px 12px;
  border-radius: 999px;
  cursor: pointer;
  transition: all .15s;
}
.hud-btn:hover { color: #fff; border-color: rgba(255, 255, 255, 0.25); }
.hud-btn.on {
  background: linear-gradient(135deg, rgba(138, 92, 255, 0.40), rgba(255, 109, 181, 0.30));
  border-color: rgba(138, 92, 255, 0.55);
  color: #fff;
}
.hud-stargate {
  background: linear-gradient(135deg, rgba(251, 191, 36, 0.25), rgba(255, 109, 181, 0.25));
  border-color: rgba(251, 191, 36, 0.45);
  color: #ffe9a8;
  font-weight: 700;
}
.hud-stargate:hover {
  border-color: rgba(251, 191, 36, 0.8);
  box-shadow: 0 0 16px rgba(251, 191, 36, 0.4);
}
.hud-stargate.busy { opacity: 0.6; cursor: wait; }
@keyframes stargatePulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(251, 191, 36, 0.5); }
  50% { box-shadow: 0 0 0 8px rgba(251, 191, 36, 0); }
}
.hud-stargate:not(.busy) { animation: stargatePulse 2.4s ease-in-out infinite; }

/* CSS 星点背景兜底 */
.galaxy-container::before,
.galaxy-container::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 0;
}
.galaxy-container::before {
  width: 1px; height: 1px;
  box-shadow:
    23px 45px rgba(255,255,255,0.85),
    67px 123px rgba(255,255,255,0.7),
    142px 89px rgba(255,255,255,0.9),
    233px 178px rgba(255,255,255,0.6),
    311px 56px rgba(255,255,255,0.8),
    389px 234px rgba(255,255,255,0.7),
    445px 102px rgba(255,255,255,0.95),
    511px 267px rgba(255,255,255,0.55),
    588px 145px rgba(255,255,255,0.75),
    645px 33px rgba(255,255,255,0.6),
    712px 198px rgba(255,255,255,0.85),
    788px 76px rgba(255,255,255,0.7),
    833px 245px rgba(255,255,255,0.55),
    901px 156px rgba(255,255,255,0.9),
    977px 289px rgba(255,255,255,0.65),
    1056px 67px rgba(255,255,255,0.8),
    1134px 212px rgba(255,255,255,0.7),
    1211px 134px rgba(255,255,255,0.85),
    45px 312px rgba(255,255,255,0.6),
    178px 378px rgba(255,255,255,0.7),
    256px 411px rgba(255,255,255,0.85),
    334px 356px rgba(255,255,255,0.55),
    423px 467px rgba(255,255,255,0.7),
    512px 389px rgba(255,255,255,0.9),
    589px 445px rgba(255,255,255,0.6),
    667px 378px rgba(255,255,255,0.75),
    756px 489px rgba(255,255,255,0.85),
    845px 401px rgba(255,255,255,0.55),
    934px 478px rgba(255,255,255,0.7),
    1011px 367px rgba(255,255,255,0.8);
  background: transparent;
  animation: starTwinkle 4s ease-in-out infinite alternate;
}
.galaxy-container::after {
  width: 1px; height: 1px;
  left: 50%;
  box-shadow:
    -411px 67px rgba(200,220,255,0.7),
    -345px 156px rgba(255,255,255,0.55),
    -278px 89px rgba(200,220,255,0.85),
    -211px 245px rgba(255,255,255,0.6),
    -156px 34px rgba(200,220,255,0.75),
    -89px 178px rgba(255,255,255,0.5),
    -23px 312px rgba(200,220,255,0.7),
    45px 234px rgba(255,255,255,0.6),
    123px 401px rgba(200,220,255,0.55),
    189px 167px rgba(255,255,255,0.85),
    267px 345px rgba(200,220,255,0.7),
    334px 78px rgba(255,255,255,0.6),
    411px 289px rgba(200,220,255,0.55),
    478px 156px rgba(255,255,255,0.75),
    545px 401px rgba(200,220,255,0.7);
  background: transparent;
  animation: starTwinkle 6s ease-in-out infinite alternate-reverse;
}
@keyframes starTwinkle {
  0%   { opacity: 0.55; }
  100% { opacity: 1.0; }
}
.galaxy-canvas { z-index: 1; }
.galaxy-cards { z-index: 2; }
</style>
