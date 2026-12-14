// e2e/seed.mjs —— 从 0 造一份「各页都有内容」的演示数据（只造数据，不做断言）
// 用法: node e2e/seed.mjs
// 输出: 新项目 id（打印到 stdout 最后一行，便于 walkthrough 复用）
const API = "http://127.0.0.1:7788/api/v1";

async function call(path, method = "GET", body) {
  const res = await fetch(API + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const j = await res.json();
  if (j.code !== 0) throw new Error(`${method} ${path} → ${j.code} ${j.message}`);
  return j.data;
}

const tag = new Date().toISOString().slice(0, 16).replace("T", " ");
const proj = await call("/projects", "POST", {
  name: `验收演示 ${tag}`, project_type: "short_drama", content_structure: "v2",
});
const P = proj.project.project_id;
console.log("项目:", P);

// ---- 剧本
const tree = await call(`/projects/${P}/script/tree`);
const ep = tree[0].episodes[0].episode_id;
const scene = await call(`/script/episodes/${ep}/scenes`, "POST", {
  location: "柴房", time_weather: "夜", int_ext: "INT",
});
await call(`/script/scenes/${scene.scene_id}`, "PATCH", {
  beat: "雨夜跪门，一句「三年了」交代身世。",
});
for (const text of [
  "三年了，我终于回来了。",
  "这半块玉，你从哪来的？",
  "我跪在这里，等一个人认我。",
  "雨夜跪门，一句三年了交代身世。",
]) {
  await call(`/script/scenes/${scene.scene_id}/lines`, "POST", { text, kind: "dialogue" });
}

// ---- 角色资产
const role = await call(`/projects/${P}/asset-v2`, "POST", { name: "云淮", type: "role" });
const detail0 = await call(`/asset-v2/${role.asset_id}`);
const look1 = detail0.looks[0];
for (const kind of ["base", "still", "front", "side", "back", "turnaround"]) {
  await call(`/asset-v2/looks/${look1.look_id}/refs`, "POST", { kind, file_path: `/${kind}.png`, locked: 0 });
}
await call(`/asset-v2/${role.asset_id}/looks`, "POST", { name: "夜行衣", tone: "冷" }).catch(() => {});
await call(`/asset-v2/${role.asset_id}/expressions`, "POST", { name: "压抑", intensity: "中" }).catch(() => {});
await call(`/asset-v2/${role.asset_id}/poses`, "POST", { name: "倚门", code: "idle" }).catch(() => {});
await call(`/asset-v2/${role.asset_id}/signatures`, "POST", {
  feature: "左眉断口", position: "左眉尾", required: 1,
}).catch(() => {});
await call(`/asset-v2/${role.asset_id}/bind-character`, "POST", {});

// ---- 场景资产 + 布局 + 机位
const sc = await call(`/projects/${P}/asset-v2`, "POST", { name: "柴房", type: "scene" });
await call(`/asset-v2/${sc.asset_id}/layout`, "PUT", { width_m: 6.2, height_m: 4.5 });
await call(`/asset-v2/${sc.asset_id}/layout/marks`, "POST",
  { kind: "door", name: "正门", x: 0.12, y: 0.84, immutable: 1 });
await call(`/asset-v2/${sc.asset_id}/layout/marks`, "POST",
  { kind: "window", name: "破窗", x: 0.78, y: 0.10, immutable: 1 });
await call(`/asset-v2/${sc.asset_id}/layout/marks`, "POST",
  { kind: "furniture", name: "柴堆", x: 0.68, y: 0.55 });
await call(`/asset-v2/${sc.asset_id}/layout/marks`, "POST",
  { kind: "stand", name: "跪位", x: 0.42, y: 0.62 });
await call(`/asset-v2/${sc.asset_id}/layout/spots`, "POST",
  { name: "正门反打", x: 0.20, y: 0.88, angle: 90, shot_size: "medium" });
await call(`/asset-v2/${sc.asset_id}/layout/spots`, "POST",
  { name: "窗侧近景", x: 0.74, y: 0.18, angle: 210, shot_size: "close" });

// 场绑定场景 + 建镜 + 补机位
await call(`/script/scenes/${scene.scene_id}`, "PATCH", { asset_id: sc.asset_id });
await call(`/script/scenes/${scene.scene_id}/shots/batch`, "POST", {
  count: 8,
  template: { shot_size: "medium", camera_move: "fixed", camera_pos: "正门反打", duration_ms: 3000 },
});
const epDetail = await call(`/script/episodes/${ep}`);
const shots = (await call(`/script/scenes/${scene.scene_id}/shots`)) || [];
// 让前两镜换不同景别/运镜，避免整场同景别连击
if (shots[1]) await call(`/script/shots/${shots[1].shot_id}`, "PATCH", { shot_size: "close", camera_move: "pan" });
if (shots[2]) await call(`/script/shots/${shots[2].shot_id}`, "PATCH", { shot_size: "wide", camera_move: "dolly", camera_pos: "窗侧近景" });

// ---- 音色 + 配音
const voice = await call(`/projects/${P}/voices`, "POST", {
  name: "青年男·冷", kind: "preset", language: "zh", gender: "男",
});
await call(`/projects/${P}/dubs/sync`, "POST", {});
const dubs = await call(`/projects/${P}/dubs`);
if (dubs[0]) {
  const d = dubs[0];
  await call(`/dubs/${d.dub_id}`, "PATCH", { voice_id: voice.voice_id, emotion: "压抑" });
  await call(`/dubs/${d.dub_id}/tracks`, "POST", {
    kind: "dialogue", file_path: "（待生成）", duration_ms: 2400, source: "手动登记",
  });
  await call(`/dubs/${d.dub_id}/voiced`, "POST", {});
  await call(`/dubs/${d.dub_id}/confirm`, "POST", {});
}

// ---- 生成任务：造 3 条，其中 1 条走到已完成
const plan = await call(`/projects/${P}/gen-preview`, "POST", {
  shot_ids: shots.slice(0, 3).map((s) => s.shot_id),
});
for (const s of plan.shots) {
  const t = await call(`/projects/${P}/gen-tasks`, "POST", {
    shot_id: s.shot_id, model_name: "seedance-2.0-mini", cost_est: s.cost_est,
  });
  if (s === plan.shots[0]) {
    await call(`/gen-tasks/${t.task_id}/confirm`, "POST", { user: "demo" });
    await call(`/gen-tasks/${t.task_id}/transition`, "POST", { to: "queued" });
    await call(`/gen-tasks/${t.task_id}/transition`, "POST", { to: "running" });
    await call(`/gen-tasks/${t.task_id}/cost`, "POST", { amount: 1.8, note: "首镜生成" });
    await call(`/gen-tasks/${t.task_id}/transition`, "POST", { to: "qc" });
    await call(`/gen-tasks/${t.task_id}/transition`, "POST", { to: "done" });
  }
}

// ---- 导出：剪映草稿 + 审片小样（后者允许占位）
for (const purpose of ["jianying", "review"]) {
  const job = await call(`/projects/${P}/export-jobs`, "POST", { purpose });
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 1500));
    const j = await call(`/export-jobs/${job.job_id}`);
    if (j.status === "done" || j.status === "failed") {
      console.log(`导出 ${purpose}: ${j.status} ${j.output_path || j.fail_reason || ""}`);
      break;
    }
  }
}

const summary = await call(`/projects/${P}/gen-stats`);
console.log("配音:", (await call(`/projects/${P}/dub-stats`)).total,
  "| 生成:", summary.total, "| 资产: 2 | 镜:", shots.length);
console.log("PROJECT_ID=" + P);
