// 沙雕动画 · 骨骼引擎 V2 · rigPresets.js
// 对标 Spine/DragonBones 的骨骼数据与动作模组（静态姿势 + 动态关键帧），前后端同构
// 素材：girl_pink_bone_ready（14 张：body/head + 双臂三段 + 双腿三段）

const BASE = 'shadiao-assets/role/parts_qb/girl_pink_bone_ready/'

// ---- 骨骼定义（Spine 风格：本地姿势 + inherit + length）----
// 坐标系：canvas y 向下；root 位于角色中心（腰），向上为负 y
export const GIRL_BONE_DEF = {
  name: 'girl_pink',
  stage: { width: 512, height: 640 },
  bones: [
    { name: 'root', parent: null, x: 256, y: 320, length: 0 },
    { name: 'body', parent: 'root', x: 0, y: 0, length: 26 },
    { name: 'head', parent: 'body', x: 0, y: -26, length: 14 },
    { name: 'arm_l_upper', parent: 'body', x: -12, y: -14, length: 16 },
    { name: 'arm_l_lower', parent: 'arm_l_upper', x: 0, y: 16, length: 14 },
    { name: 'arm_l_hand', parent: 'arm_l_lower', x: 0, y: 14, length: 6 },
    { name: 'arm_r_upper', parent: 'body', x: 12, y: -14, length: 16 },
    { name: 'arm_r_lower', parent: 'arm_r_upper', x: 0, y: 16, length: 14 },
    { name: 'arm_r_hand', parent: 'arm_r_lower', x: 0, y: 14, length: 6 },
    { name: 'leg_l_upper', parent: 'body', x: -7, y: 24, length: 18 },
    { name: 'leg_l_lower', parent: 'leg_l_upper', x: 0, y: 18, length: 16 },
    { name: 'leg_l_foot', parent: 'leg_l_lower', x: 0, y: 16, length: 8 },
    { name: 'leg_r_upper', parent: 'body', x: 7, y: 24, length: 18 },
    { name: 'leg_r_lower', parent: 'leg_r_upper', x: 0, y: 18, length: 16 },
    { name: 'leg_r_foot', parent: 'leg_r_lower', x: 0, y: 16, length: 8 },
  ],
  // 部位槽：bone 挂载点 + 素材锚点（pivot 为图内比例 0..1）+ 本地偏移/缩放/层级
  slots: [
    { name: 'body', bone: 'body', src: BASE + 'body.png', pivotX: 0.5, pivotY: 0.42, z: 0 },
    { name: 'arm_r_upper', bone: 'arm_r_upper', src: BASE + 'arm_r_upper.png', pivotX: 0.5, pivotY: 0.14, z: 1 },
    { name: 'arm_r_lower', bone: 'arm_r_lower', src: BASE + 'arm_r_lower.png', pivotX: 0.5, pivotY: 0.14, z: 2 },
    { name: 'arm_r_hand', bone: 'arm_r_hand', src: BASE + 'arm_r_hand.png', pivotX: 0.5, pivotY: 0.35, z: 3 },
    { name: 'arm_l_upper', bone: 'arm_l_upper', src: BASE + 'arm_l_upper.png', pivotX: 0.5, pivotY: 0.14, z: 4 },
    { name: 'arm_l_lower', bone: 'arm_l_lower', src: BASE + 'arm_l_lower.png', pivotX: 0.5, pivotY: 0.14, z: 5 },
    { name: 'arm_l_hand', bone: 'arm_l_hand', src: BASE + 'arm_l_hand.png', pivotX: 0.5, pivotY: 0.35, z: 6 },
    { name: 'leg_l_upper', bone: 'leg_l_upper', src: BASE + 'leg_l_upper.png', pivotX: 0.5, pivotY: 0.12, z: 7 },
    { name: 'leg_l_lower', bone: 'leg_l_lower', src: BASE + 'leg_l_lower.png', pivotX: 0.5, pivotY: 0.12, z: 8 },
    { name: 'leg_l_foot', bone: 'leg_l_foot', src: BASE + 'leg_l_foot.png', pivotX: 0.5, pivotY: 0.2, z: 9 },
    { name: 'leg_r_upper', bone: 'leg_r_upper', src: BASE + 'leg_r_upper.png', pivotX: 0.5, pivotY: 0.12, z: 10 },
    { name: 'leg_r_lower', bone: 'leg_r_lower', src: BASE + 'leg_r_lower.png', pivotX: 0.5, pivotY: 0.12, z: 11 },
    { name: 'leg_r_foot', bone: 'leg_r_foot', src: BASE + 'leg_r_foot.png', pivotX: 0.5, pivotY: 0.2, z: 12 },
    { name: 'head', bone: 'head', src: BASE + 'head.png', pivotX: 0.5, pivotY: 0.5, z: 13 },
  ],
}

// 骨中文名（面板/时间轴用）
export const RIG_BONE_LABELS = {
  root: '根', body: '身体', head: '头',
  arm_l_upper: '左大臂', arm_l_lower: '左小臂', arm_l_hand: '左手',
  arm_r_upper: '右大臂', arm_r_lower: '右小臂', arm_r_hand: '右手',
  leg_l_upper: '左大腿', leg_l_lower: '左小腿', leg_l_foot: '左脚',
  leg_r_upper: '右大腿', leg_r_lower: '右小腿', leg_r_foot: '右脚',
}

// ---- 动作模组（V2 轨道格式：t 秒；rotation 度；dy/dx 位移（root/body 用）；scaleX/scaleY）----
// static: 静态姿势（单帧）；dynamic: 动态关键帧
export const RIG_ACTIONS = [
  // ---------- 静态 ----------
  { name: '站姿', icon: '🧍', mode: 'static', label: '自然站立（绑定姿势）',
    pose: {} },
  { name: '叉腰', icon: '🙌', mode: 'static', label: '双手叉腰 + 微歪头',
    pose: {
      arm_l_upper: { rotation: 70 }, arm_l_lower: { rotation: -115 }, arm_l_hand: { rotation: -10 },
      arm_r_upper: { rotation: -70 }, arm_r_lower: { rotation: 115 }, arm_r_hand: { rotation: 10 },
      head: { rotation: 6 },
    } },
  { name: '敬礼', icon: '🫡', mode: 'static', label: '右手敬礼 + 左手背后',
    pose: {
      arm_r_upper: { rotation: -95 }, arm_r_lower: { rotation: 10 }, arm_r_hand: { rotation: 0 },
      arm_l_upper: { rotation: 55 }, arm_l_lower: { rotation: 95 }, arm_l_hand: { rotation: 0 },
      head: { rotation: -3 },
    } },
  { name: '抱臂', icon: '🤨', mode: 'static', label: '双臂抱胸 + 身体微侧',
    pose: {
      arm_l_upper: { rotation: 45 }, arm_l_lower: { rotation: 130 }, arm_l_hand: { rotation: 20 },
      arm_r_upper: { rotation: -45 }, arm_r_lower: { rotation: -130 }, arm_r_hand: { rotation: -20 },
      body: { rotation: 3 },
    } },
  { name: '瘫坐', icon: '🪑', mode: 'static', label: '瘫坐（身体后仰 + 腿前伸）',
    pose: {
      body: { rotation: -20, dy: 40 },
      head: { rotation: 8 },
      leg_l_upper: { rotation: 60 }, leg_l_lower: { rotation: -15 },
      leg_r_upper: { rotation: 60 }, leg_r_lower: { rotation: -15 },
      arm_l_upper: { rotation: 25 }, arm_l_lower: { rotation: 45 },
      arm_r_upper: { rotation: -25 }, arm_r_lower: { rotation: -45 },
    } },

  // ---------- 动态 ----------
  { name: '挥手', icon: '👋', mode: 'dynamic', duration: 1.6, loop: true, label: '右臂抬起挥手 + 头微摆',
    tracks: {
      arm_r_upper: [
        { t: 0, rotation: 0 }, { t: 0.25, rotation: -100 }, { t: 0.45, rotation: -85 },
        { t: 0.7, rotation: -105 }, { t: 0.9, rotation: -82 }, { t: 1.2, rotation: -105 },
        { t: 1.45, rotation: -85 }, { t: 1.6, rotation: -100 } ],
      arm_r_lower: [
        { t: 0, rotation: 0 }, { t: 0.25, rotation: 15 }, { t: 0.45, rotation: 55 },
        { t: 0.7, rotation: 15 }, { t: 0.9, rotation: 60 }, { t: 1.2, rotation: 15 },
        { t: 1.45, rotation: 55 }, { t: 1.6, rotation: 15 } ],
      arm_r_hand: [ { t: 0, rotation: 0 }, { t: 0.25, rotation: 40 }, { t: 0.7, rotation: -30 }, { t: 1.2, rotation: 40 }, { t: 1.6, rotation: 0 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: 8 }, { t: 0.8, rotation: -6 }, { t: 1.2, rotation: 8 }, { t: 1.6, rotation: 0 } ],
      body: [ { t: 0, dy: 0 }, { t: 0.4, dy: -4 }, { t: 0.8, dy: 0 }, { t: 1.2, dy: -4 }, { t: 1.6, dy: 0 } ],
    } },
  { name: '走路', icon: '🚶', mode: 'dynamic', duration: 1.2, loop: true, label: '双腿屈膝交替 + 双臂摆 + 身体弹跳（走路协调）',
    tracks: {
      leg_l_upper: [ { t: 0, rotation: 25 }, { t: 0.3, rotation: -25 }, { t: 0.6, rotation: 25 }, { t: 0.9, rotation: -25 }, { t: 1.2, rotation: 25 } ],
      leg_l_lower: [ { t: 0, rotation: 40 }, { t: 0.3, rotation: 10 }, { t: 0.6, rotation: 40 }, { t: 0.9, rotation: 10 }, { t: 1.2, rotation: 40 } ],
      leg_l_foot: [ { t: 0, rotation: -10 }, { t: 0.3, rotation: 15 }, { t: 0.6, rotation: -10 }, { t: 0.9, rotation: 15 }, { t: 1.2, rotation: -10 } ],
      leg_r_upper: [ { t: 0, rotation: -25 }, { t: 0.3, rotation: 25 }, { t: 0.6, rotation: -25 }, { t: 0.9, rotation: 25 }, { t: 1.2, rotation: -25 } ],
      leg_r_lower: [ { t: 0, rotation: 10 }, { t: 0.3, rotation: 40 }, { t: 0.6, rotation: 10 }, { t: 0.9, rotation: 40 }, { t: 1.2, rotation: 10 } ],
      leg_r_foot: [ { t: 0, rotation: 15 }, { t: 0.3, rotation: -10 }, { t: 0.6, rotation: 15 }, { t: 0.9, rotation: -10 }, { t: 1.2, rotation: 15 } ],
      arm_l_upper: [ { t: 0, rotation: 20 }, { t: 0.3, rotation: -20 }, { t: 0.6, rotation: 20 }, { t: 0.9, rotation: -20 }, { t: 1.2, rotation: 20 } ],
      arm_l_lower: [ { t: 0, rotation: -15 }, { t: 0.3, rotation: 10 }, { t: 0.6, rotation: -15 }, { t: 0.9, rotation: 10 }, { t: 1.2, rotation: -15 } ],
      arm_r_upper: [ { t: 0, rotation: -20 }, { t: 0.3, rotation: 20 }, { t: 0.6, rotation: -20 }, { t: 0.9, rotation: 20 }, { t: 1.2, rotation: -20 } ],
      arm_r_lower: [ { t: 0, rotation: 10 }, { t: 0.3, rotation: -15 }, { t: 0.6, rotation: 10 }, { t: 0.9, rotation: -15 }, { t: 1.2, rotation: 10 } ],
      body: [ { t: 0, rotation: 0, dy: 0 }, { t: 0.15, rotation: 2, dy: -6 }, { t: 0.3, rotation: -2, dy: 0 }, { t: 0.45, rotation: 2, dy: -6 }, { t: 0.6, rotation: 0, dy: 0 }, { t: 0.75, rotation: 2, dy: -6 }, { t: 0.9, rotation: -2, dy: 0 }, { t: 1.05, rotation: 2, dy: -6 }, { t: 1.2, rotation: 0, dy: 0 } ],
    } },
  { name: '跑步', icon: '🏃', mode: 'dynamic', duration: 1.0, loop: true, label: '大步奔跑：腿大幅交替 + 身体前倾',
    tracks: {
      leg_l_upper: [ { t: 0, rotation: 45 }, { t: 0.25, rotation: -35 }, { t: 0.5, rotation: 45 }, { t: 0.75, rotation: -35 }, { t: 1, rotation: 45 } ],
      leg_l_lower: [ { t: 0, rotation: 60 }, { t: 0.25, rotation: 20 }, { t: 0.5, rotation: 60 }, { t: 0.75, rotation: 20 }, { t: 1, rotation: 60 } ],
      leg_l_foot: [ { t: 0, rotation: -20 }, { t: 0.25, rotation: 20 }, { t: 0.5, rotation: -20 }, { t: 0.75, rotation: 20 }, { t: 1, rotation: -20 } ],
      leg_r_upper: [ { t: 0, rotation: -35 }, { t: 0.25, rotation: 45 }, { t: 0.5, rotation: -35 }, { t: 0.75, rotation: 45 }, { t: 1, rotation: -35 } ],
      leg_r_lower: [ { t: 0, rotation: 20 }, { t: 0.25, rotation: 60 }, { t: 0.5, rotation: 20 }, { t: 0.75, rotation: 60 }, { t: 1, rotation: 20 } ],
      leg_r_foot: [ { t: 0, rotation: 20 }, { t: 0.25, rotation: -20 }, { t: 0.5, rotation: 20 }, { t: 0.75, rotation: -20 }, { t: 1, rotation: 20 } ],
      arm_l_upper: [ { t: 0, rotation: 45 }, { t: 0.25, rotation: -40 }, { t: 0.5, rotation: 45 }, { t: 0.75, rotation: -40 }, { t: 1, rotation: 45 } ],
      arm_r_upper: [ { t: 0, rotation: -40 }, { t: 0.25, rotation: 45 }, { t: 0.5, rotation: -40 }, { t: 0.75, rotation: 45 }, { t: 1, rotation: -40 } ],
      body: [ { t: 0, rotation: -12, dy: -8 }, { t: 0.25, rotation: -12, dy: 0 }, { t: 0.5, rotation: -12, dy: -8 }, { t: 0.75, rotation: -12, dy: 0 }, { t: 1, rotation: -12, dy: -8 } ],
    } },
  { name: '跳跃', icon: '🤸', mode: 'dynamic', duration: 1.4, loop: true, label: '起跳腾空 + 屈膝收腿 + 双臂上举',
    tracks: {
      body: [ { t: 0, dy: 0 }, { t: 0.3, dy: -26, curve: 'easeOut' }, { t: 0.6, dy: -34 }, { t: 0.9, dy: -10, curve: 'easeIn' }, { t: 1.4, dy: 0 } ],
      leg_l_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 25 }, { t: 0.6, rotation: 40 }, { t: 0.9, rotation: 10 }, { t: 1.4, rotation: 0 } ],
      leg_l_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 70 }, { t: 0.6, rotation: 80 }, { t: 0.9, rotation: 30 }, { t: 1.4, rotation: 0 } ],
      leg_r_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -25 }, { t: 0.6, rotation: -40 }, { t: 0.9, rotation: -10 }, { t: 1.4, rotation: 0 } ],
      leg_r_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -70 }, { t: 0.6, rotation: -80 }, { t: 0.9, rotation: -30 }, { t: 1.4, rotation: 0 } ],
      arm_l_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 150 }, { t: 0.6, rotation: 160 }, { t: 0.9, rotation: 60 }, { t: 1.4, rotation: 0 } ],
      arm_l_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 20 }, { t: 0.6, rotation: 30 }, { t: 0.9, rotation: 60 }, { t: 1.4, rotation: 0 } ],
      arm_r_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -150 }, { t: 0.6, rotation: -160 }, { t: 0.9, rotation: -60 }, { t: 1.4, rotation: 0 } ],
      arm_r_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -20 }, { t: 0.6, rotation: -30 }, { t: 0.9, rotation: -60 }, { t: 1.4, rotation: 0 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.6, rotation: -4 }, { t: 1.4, rotation: 0 } ],
    } },
  { name: '欢呼', icon: '🎉', mode: 'dynamic', duration: 2.0, loop: true, label: '蹦跳欢呼：身体弹跳 + 双臂高举挥舞',
    tracks: {
      body: [ { t: 0, dy: 0 }, { t: 0.25, dy: -22 }, { t: 0.5, dy: 0 }, { t: 0.75, dy: -22 }, { t: 1.0, dy: 0 }, { t: 1.25, dy: -22 }, { t: 1.5, dy: 0 }, { t: 1.75, dy: -22 }, { t: 2.0, dy: 0 } ],
      leg_l_upper: [ { t: 0, rotation: 15 }, { t: 0.25, rotation: -15 }, { t: 0.5, rotation: 15 }, { t: 0.75, rotation: -15 }, { t: 1.0, rotation: 15 }, { t: 1.25, rotation: -15 }, { t: 1.5, rotation: 15 }, { t: 1.75, rotation: -15 }, { t: 2.0, rotation: 15 } ],
      leg_l_lower: [ { t: 0, rotation: 35 }, { t: 0.25, rotation: 5 }, { t: 0.5, rotation: 35 }, { t: 0.75, rotation: 5 }, { t: 1.0, rotation: 35 }, { t: 1.25, rotation: 5 }, { t: 1.5, rotation: 35 }, { t: 1.75, rotation: 5 }, { t: 2.0, rotation: 35 } ],
      leg_r_upper: [ { t: 0, rotation: -15 }, { t: 0.25, rotation: 15 }, { t: 0.5, rotation: -15 }, { t: 0.75, rotation: 15 }, { t: 1.0, rotation: -15 }, { t: 1.25, rotation: 15 }, { t: 1.5, rotation: -15 }, { t: 1.75, rotation: 15 }, { t: 2.0, rotation: -15 } ],
      leg_r_lower: [ { t: 0, rotation: 5 }, { t: 0.25, rotation: 35 }, { t: 0.5, rotation: 5 }, { t: 0.75, rotation: 35 }, { t: 1.0, rotation: 5 }, { t: 1.25, rotation: 35 }, { t: 1.5, rotation: 5 }, { t: 1.75, rotation: 35 }, { t: 2.0, rotation: 5 } ],
      arm_l_upper: [ { t: 0, rotation: -160 }, { t: 0.5, rotation: -120 }, { t: 1.0, rotation: -160 }, { t: 1.5, rotation: -120 }, { t: 2.0, rotation: -160 } ],
      arm_l_lower: [ { t: 0, rotation: 20 }, { t: 0.5, rotation: 45 }, { t: 1.0, rotation: 20 }, { t: 1.5, rotation: 45 }, { t: 2.0, rotation: 20 } ],
      arm_r_upper: [ { t: 0, rotation: 160 }, { t: 0.5, rotation: 120 }, { t: 1.0, rotation: 160 }, { t: 1.5, rotation: 120 }, { t: 2.0, rotation: 160 } ],
      arm_r_lower: [ { t: 0, rotation: -20 }, { t: 0.5, rotation: -45 }, { t: 1.0, rotation: -20 }, { t: 1.5, rotation: -45 }, { t: 2.0, rotation: -20 } ],
      head: [ { t: 0, rotation: 5 }, { t: 0.5, rotation: -5 }, { t: 1.0, rotation: 5 }, { t: 1.5, rotation: -5 }, { t: 2.0, rotation: 5 } ],
    } },
  { name: '出拳', icon: '🥊', mode: 'dynamic', duration: 1.6, loop: false, label: '右冲拳：上臂前伸 + 下臂伸直 + 受击后撤',
    tracks: {
      arm_r_upper: [ { t: 0, rotation: 0 }, { t: 0.15, rotation: -80 }, { t: 0.35, rotation: -60 }, { t: 0.55, rotation: -85 }, { t: 0.8, rotation: 0 } ],
      arm_r_lower: [ { t: 0, rotation: 0 }, { t: 0.15, rotation: 10 }, { t: 0.35, rotation: 40 }, { t: 0.55, rotation: 5 }, { t: 0.8, rotation: 0 } ],
      arm_l_upper: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: 30 }, { t: 0.5, rotation: 45 }, { t: 0.8, rotation: 0 } ],
      arm_l_lower: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: 60 }, { t: 0.5, rotation: 80 }, { t: 0.8, rotation: 0 } ],
      body: [ { t: 0, rotation: 0, dy: 0 }, { t: 0.15, rotation: 4, dy: -4 }, { t: 0.35, rotation: -2, dy: 0 }, { t: 0.55, rotation: 4, dy: -4 }, { t: 0.8, rotation: 0, dy: 0 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.15, rotation: 6 }, { t: 0.35, rotation: -2 }, { t: 0.55, rotation: 6 }, { t: 0.8, rotation: 0 } ],
    } },
  { name: '受击', icon: '💥', mode: 'dynamic', duration: 1.2, loop: false, label: '头后仰 + 身体后倾 + 双臂上甩',
    tracks: {
      head: [ { t: 0, rotation: 0 }, { t: 0.2, rotation: -25 }, { t: 0.5, rotation: 15 }, { t: 0.8, rotation: -12 }, { t: 1.2, rotation: -20 } ],
      body: [ { t: 0, rotation: 0, dy: 0 }, { t: 0.2, rotation: 8, dy: 8 }, { t: 0.5, rotation: -4, dy: 4 }, { t: 0.8, rotation: 6, dy: 8 }, { t: 1.2, rotation: 4, dy: 6 } ],
      arm_l_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 60 }, { t: 1.2, rotation: 45 } ],
      arm_l_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 50 }, { t: 1.2, rotation: 40 } ],
      arm_r_upper: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -60 }, { t: 1.2, rotation: -45 } ],
      arm_r_lower: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -50 }, { t: 1.2, rotation: -40 } ],
    } },
  { name: '转圈', icon: '🌀', mode: 'dynamic', duration: 2.0, loop: true, label: '原地转圈（root 旋转）+ 双臂平举',
    tracks: {
      root: [ { t: 0, rotation: 0 }, { t: 0.5, rotation: 90 }, { t: 1.0, rotation: 180 }, { t: 1.5, rotation: 270 }, { t: 2.0, rotation: 360 } ],
      arm_l_upper: [ { t: 0, rotation: 80 }, { t: 2.0, rotation: 80 } ],
      arm_l_lower: [ { t: 0, rotation: 10 }, { t: 2.0, rotation: 10 } ],
      arm_r_upper: [ { t: 0, rotation: -80 }, { t: 2.0, rotation: -80 } ],
      arm_r_lower: [ { t: 0, rotation: -10 }, { t: 2.0, rotation: -10 } ],
    } },
  { name: '倒地', icon: '😵', mode: 'dynamic', duration: 1.6, loop: false, label: '前扑倒地（身体旋转 90°）',
    tracks: {
      body: [ { t: 0, rotation: 0, dy: 0 }, { t: 0.4, rotation: -30, dy: 10 }, { t: 0.8, rotation: -70, dy: 30 }, { t: 1.2, rotation: -90, dy: 60 }, { t: 1.6, rotation: -90, dy: 60 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: 15 }, { t: 1.6, rotation: 20 } ],
      arm_l_upper: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: 120 }, { t: 1.6, rotation: 140 } ],
      arm_l_lower: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: 40 }, { t: 1.6, rotation: 50 } ],
      arm_r_upper: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: -120 }, { t: 1.6, rotation: -140 } ],
      arm_r_lower: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: -40 }, { t: 1.6, rotation: -50 } ],
      leg_l_upper: [ { t: 0, rotation: 0 }, { t: 0.8, rotation: -40 }, { t: 1.6, rotation: -30 } ],
      leg_r_upper: [ { t: 0, rotation: 0 }, { t: 0.8, rotation: 40 }, { t: 1.6, rotation: 30 } ],
    } },
  { name: '弹跳', icon: '🦘', mode: 'dynamic', duration: 1.0, loop: true, label: '原地弹跳（高频小幅）',
    tracks: {
      body: [ { t: 0, dy: 0 }, { t: 0.12, dy: -18 }, { t: 0.25, dy: 0 }, { t: 0.37, dy: -18 }, { t: 0.5, dy: 0 }, { t: 0.62, dy: -18 }, { t: 0.75, dy: 0 }, { t: 0.87, dy: -18 }, { t: 1.0, dy: 0 } ],
      leg_l_lower: [ { t: 0, rotation: 30 }, { t: 0.12, rotation: 45 }, { t: 0.25, rotation: 30 }, { t: 0.37, rotation: 45 }, { t: 0.5, rotation: 30 }, { t: 0.62, rotation: 45 }, { t: 0.75, rotation: 30 }, { t: 0.87, rotation: 45 }, { t: 1.0, rotation: 30 } ],
      leg_r_lower: [ { t: 0, rotation: -30 }, { t: 0.12, rotation: -45 }, { t: 0.25, rotation: -30 }, { t: 0.37, rotation: -45 }, { t: 0.5, rotation: -30 }, { t: 0.62, rotation: -45 }, { t: 0.75, rotation: -30 }, { t: 0.87, rotation: -45 }, { t: 1.0, rotation: -30 } ],
      arm_l_upper: [ { t: 0, rotation: 30 }, { t: 0.12, rotation: 40 }, { t: 0.25, rotation: 30 }, { t: 0.37, rotation: 40 }, { t: 0.5, rotation: 30 }, { t: 0.62, rotation: 40 }, { t: 0.75, rotation: 30 }, { t: 0.87, rotation: 40 }, { t: 1.0, rotation: 30 } ],
      arm_r_upper: [ { t: 0, rotation: -30 }, { t: 0.12, rotation: -40 }, { t: 0.25, rotation: -30 }, { t: 0.37, rotation: -40 }, { t: 0.5, rotation: -30 }, { t: 0.62, rotation: -40 }, { t: 0.75, rotation: -30 }, { t: 0.87, rotation: -40 }, { t: 1.0, rotation: -30 } ],
    } },
  { name: '晕眩', icon: '💫', mode: 'dynamic', duration: 1.8, loop: true, label: '晕眩摇摆：身体左右晃 + 头歪',
    tracks: {
      body: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: 12 }, { t: 0.6, rotation: -12 }, { t: 0.9, rotation: 12 }, { t: 1.2, rotation: -12 }, { t: 1.5, rotation: 6 }, { t: 1.8, rotation: 0 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.3, rotation: -18 }, { t: 0.6, rotation: 18 }, { t: 0.9, rotation: -18 }, { t: 1.2, rotation: 18 }, { t: 1.5, rotation: -10 }, { t: 1.8, rotation: 0 } ],
      arm_l_upper: [ { t: 0, rotation: 60 }, { t: 1.8, rotation: 60 } ],
      arm_l_lower: [ { t: 0, rotation: 30 }, { t: 1.8, rotation: 30 } ],
      arm_r_upper: [ { t: 0, rotation: -60 }, { t: 1.8, rotation: -60 } ],
      arm_r_lower: [ { t: 0, rotation: -30 }, { t: 1.8, rotation: -30 } ],
    } },
  { name: '舞动', icon: '💃', mode: 'dynamic', duration: 1.6, loop: true, label: '左右摇摆舞：身体摆 + 双臂波浪',
    tracks: {
      body: [ { t: 0, rotation: 0, dy: 0 }, { t: 0.2, rotation: 10, dy: -8 }, { t: 0.4, rotation: 0, dy: 0 }, { t: 0.6, rotation: -10, dy: -8 }, { t: 0.8, rotation: 0, dy: 0 }, { t: 1.0, rotation: 10, dy: -8 }, { t: 1.2, rotation: 0, dy: 0 }, { t: 1.4, rotation: -10, dy: -8 }, { t: 1.6, rotation: 0, dy: 0 } ],
      arm_l_upper: [ { t: 0, rotation: 40 }, { t: 0.4, rotation: 90 }, { t: 0.8, rotation: 40 }, { t: 1.2, rotation: 90 }, { t: 1.6, rotation: 40 } ],
      arm_l_lower: [ { t: 0, rotation: 60 }, { t: 0.4, rotation: 20 }, { t: 0.8, rotation: 60 }, { t: 1.2, rotation: 20 }, { t: 1.6, rotation: 60 } ],
      arm_r_upper: [ { t: 0, rotation: -90 }, { t: 0.4, rotation: -40 }, { t: 0.8, rotation: -90 }, { t: 1.2, rotation: -40 }, { t: 1.6, rotation: -90 } ],
      arm_r_lower: [ { t: 0, rotation: -20 }, { t: 0.4, rotation: -60 }, { t: 0.8, rotation: -20 }, { t: 1.2, rotation: -60 }, { t: 1.6, rotation: -20 } ],
      head: [ { t: 0, rotation: 0 }, { t: 0.4, rotation: 12 }, { t: 0.8, rotation: 0 }, { t: 1.2, rotation: -12 }, { t: 1.6, rotation: 0 } ],
    } },
]

// 静态姿势 → 空轨道（编辑器用）
export function poseToTracks(pose) {
  const tr = {}
  for (const name of Object.keys(pose)) tr[name] = [{ t: 0, ...pose[name] }]
  return tr
}

export default { GIRL_BONE_DEF, RIG_BONE_LABELS, RIG_ACTIONS, poseToTracks }
