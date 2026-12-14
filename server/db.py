# -*- coding: utf-8 -*-
"""
本地 SQLite 数据层 —— 严格按知识库 SCHEMA_INDEX §2 落地。
personal_local_only 模式：单用户、积分 mock、无云端依赖。
所有表名 snake_case，PK 为 UUID（TEXT），枚举以 TEXT + CHECK 约束。
"""
import os
import logging
import sqlite3
import uuid
import time
import json
from contextlib import contextmanager

logger = logging.getLogger("manju.db")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_db_path():
    """解析运行时数据库路径（跨机器可移植）。

    优先使用 MANJU_DB_PATH 覆盖（用户/部署可指定任意可写位置）。
    未设置时：默认项目内 data/manju_app.db（随应用解压目录走，跨电脑/盘符均可写）。

    不写死本机绝对路径：换到别的电脑会因路径不同（用户名/盘符）而目录不存在，
    导致 sqlite 无法打开数据库、后端启动即崩溃。
    """
    override = os.environ.get("MANJU_DB_PATH")
    if override:
        return override
    # 跨机器默认：项目内 data/manju_app.db。
    return os.path.join(BASE, "data", "manju_app.db")


DB_PATH = _resolve_db_path()

# 确保 DB 父目录存在（sqlite 不会自动创建多级目录）。
try:
    _db_parent = os.path.dirname(DB_PATH)
    if _db_parent:
        os.makedirs(_db_parent, exist_ok=True)
except Exception:
    pass

SINGLE_USER_ID = "00000000-0000-0000-0000-000000000001"
DEFAULT_POINTS = 1999995162  # 手册 §5/§6/TERMINOLOGY 规定本地模拟默认值

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
  user_id      TEXT PRIMARY KEY,
  nickname     VARCHAR(64) NOT NULL DEFAULT '小志',
  avatar_url   TEXT,
  membership_tier TEXT NOT NULL DEFAULT 'personal'
                CHECK (membership_tier IN ('personal','vip','ultimate_vip','ultimate_svip')),
  points_balance BIGINT NOT NULL DEFAULT 1999995162,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS projects (
  project_id   TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(user_id),
  name         VARCHAR(128) NOT NULL,
  description  TEXT,
  project_type TEXT NOT NULL DEFAULT 'short_drama'
                CHECK (project_type IN ('short_drama','memoir')),
  thumbnail_url TEXT,
  ratio        TEXT NOT NULL DEFAULT '16:9'
                CHECK (ratio IN ('16:9','9:16','1:1','4:3','21:9')),
  resolution   TEXT NOT NULL DEFAULT '720p'
                CHECK (resolution IN ('480p','720p','1080p','2k','4k')),
  preset_id    TEXT NOT NULL DEFAULT 'flash-long'
                CHECK (preset_id IN ('pro','flash-short','flash-long','max')),
  is_favorite  INTEGER NOT NULL DEFAULT 0,
  is_draft     INTEGER NOT NULL DEFAULT 0,
  progress     INTEGER NOT NULL DEFAULT 0,
  tags         TEXT,
  ai_model     TEXT DEFAULT 'seedance-2.0-pro',
  engine       TEXT DEFAULT 'online',
  deleted_at   TIMESTAMP,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  last_opened_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS segments (
  segment_id   TEXT PRIMARY KEY,
  project_id   TEXT NOT NULL REFERENCES projects(project_id),
  "index"      INTEGER NOT NULL,
  title        VARCHAR(128) DEFAULT '片段',
  duration     INTEGER NOT NULL DEFAULT 12 CHECK (duration IN (5,8,10,12,15)),
  shot_count   INTEGER NOT NULL DEFAULT 3,
  generation_task_id TEXT,
  video_url    TEXT,
  thumbnail_url TEXT,
  status       TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft','saved','generating','succeeded','failed','cancelled')),
  scene_description TEXT,
  audio_enabled INTEGER NOT NULL DEFAULT 1,
  asset_humanize INTEGER NOT NULL DEFAULT 1,
  return_last_frame INTEGER NOT NULL DEFAULT 0,
  seed         INTEGER NOT NULL DEFAULT -1,
  resolution   VARCHAR(8),
  ratio        VARCHAR(8),
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS shots (
  shot_id      TEXT PRIMARY KEY,
  segment_id   TEXT NOT NULL REFERENCES segments(segment_id),
  "index"      INTEGER NOT NULL,
  duration     INTEGER NOT NULL DEFAULT 4 CHECK (duration > 0),
  shot_type    TEXT,
  camera_movement TEXT,
  camera_angle TEXT,
  focal_length VARCHAR(16),
  description  TEXT,
  voiceover    TEXT,
  dialogue     TEXT,
  asset_refs   TEXT,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS assets (
  asset_id     TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(user_id),
  name         VARCHAR(128) NOT NULL,
  type         TEXT NOT NULL CHECK (type IN ('role','scene','prop','voice')),
  role_type    TEXT CHECK (role_type IN ('protagonist','supporting','antagonist')),
  description  TEXT,
  cover_url    TEXT,
  tags         TEXT,
  is_global    INTEGER NOT NULL DEFAULT 1,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS asset_stages (
  stage_id     TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(asset_id),
  stage_name   TEXT NOT NULL,
  age          INTEGER NOT NULL,
  reference_image_url TEXT NOT NULL DEFAULT '',
  face_vector  BLOB,
  selected     INTEGER NOT NULL DEFAULT 0,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS segment_asset_refs (
  ref_id       TEXT PRIMARY KEY,
  segment_id   TEXT NOT NULL REFERENCES segments(segment_id),
  asset_id     TEXT NOT NULL REFERENCES assets(asset_id),
  asset_type   TEXT NOT NULL CHECK (asset_type IN ('role','scene','prop')),
  stage_id     TEXT,
  used_in      TEXT CHECK (used_in IN ('shot','scene_description','summary')),
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS generation_tasks (
  task_id      TEXT PRIMARY KEY,
  segment_id   TEXT NOT NULL REFERENCES segments(segment_id),
  runninghub_task_id VARCHAR(64),
  local_task_id VARCHAR(64) NOT NULL,
  model_id     VARCHAR(64) NOT NULL DEFAULT 'seedance-2.0-mini',
  params       TEXT,
  asset_refs_snapshot TEXT,
  asset_humanize INTEGER NOT NULL DEFAULT 0,
  return_last_frame INTEGER NOT NULL DEFAULT 0,
  seed         INTEGER NOT NULL DEFAULT -1,
  pre_auth_id  TEXT NOT NULL,
  cost_credits INTEGER,
  result_url   TEXT,
  thumbnail_url TEXT,
  status       TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','succeeded','failed','cancelled','retrying')),
  priority     INTEGER NOT NULL DEFAULT 0,
  retry_count  INTEGER NOT NULL DEFAULT 0,
  error_code   VARCHAR(32),
  error_message TEXT,
  started_at   TIMESTAMP,
  finished_at  TIMESTAMP,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS generation_logs (
  log_id       TEXT PRIMARY KEY,
  task_id      TEXT NOT NULL REFERENCES generation_tasks(task_id),
  level        TEXT NOT NULL DEFAULT 'info' CHECK (level IN ('info','warning','error')),
  message      TEXT NOT NULL,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS point_transactions (
  txn_id       TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(user_id),
  amount       INTEGER NOT NULL,
  type         TEXT NOT NULL CHECK (type IN ('estimated','deducted','refunded','recharged','rewarded','expired')),
  task_id      TEXT,
  idempotency_key TEXT NOT NULL UNIQUE,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS messages (
  message_id   TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(user_id),
  type         TEXT NOT NULL CHECK (type IN ('system','task','credits','activity')),
  title        VARCHAR(128) NOT NULL,
  content      TEXT NOT NULL,
  action_url   VARCHAR(255),
  is_read      INTEGER NOT NULL DEFAULT 0,
  is_pinned    INTEGER NOT NULL DEFAULT 0,
  expires_at   TIMESTAMP,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS operation_logs (
  log_id       TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(user_id),
  action       VARCHAR(32) NOT NULL,
  object_type  VARCHAR(32),
  object_id    TEXT,
  object_name  VARCHAR(128),
  diff         TEXT,
  status       TEXT NOT NULL DEFAULT 'success' CHECK (status IN ('success','failed')),
  cost_credits INTEGER NOT NULL DEFAULT 0,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS settings (
  key          VARCHAR(64) PRIMARY KEY,
  value        TEXT NOT NULL,
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS templates (
  template_id  TEXT PRIMARY KEY,
  name         VARCHAR(128) NOT NULL,
  category     TEXT CHECK (category IN ('drama','ad','holiday','business','vlog','knowledge')),
  preset       TEXT NOT NULL,
  duration_s   INTEGER NOT NULL DEFAULT 60,
  ratio        VARCHAR(8) NOT NULL DEFAULT '16:9',
  resolution   VARCHAR(8) NOT NULL DEFAULT '720p',
  tags         TEXT,
  use_count    INTEGER NOT NULL DEFAULT 0,
  rating       REAL,
  owner_id     TEXT,
  is_public    INTEGER NOT NULL DEFAULT 0,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS memoirs (
  memoir_id    TEXT PRIMARY KEY,
  project_id   TEXT NOT NULL REFERENCES projects(project_id),
  subject_name VARCHAR(128) NOT NULL,
  background_text TEXT,
  storyboard_count INTEGER NOT NULL DEFAULT 4,
  target_ratio VARCHAR(8) NOT NULL DEFAULT '16:9',
  target_resolution VARCHAR(8) NOT NULL DEFAULT '720p',
  enhance_emotion VARCHAR(64),
  exclude_content TEXT,
  reference_photos TEXT,
  timeline_events TEXT,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS memoir_chapters (
  chapter_id   TEXT PRIMARY KEY,
  memoir_id    TEXT NOT NULL REFERENCES memoirs(memoir_id),
  chapter_index INTEGER NOT NULL,
  title        VARCHAR(128) NOT NULL,
  era          VARCHAR(64),
  emotion      VARCHAR(64),
  storyboard_image_url TEXT,
  storyboard_prompt TEXT,
  shot_data    TEXT,
  audio_notes  TEXT,
  color_palette TEXT,
  mood_keywords TEXT,
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS llm_call_logs (
  id            TEXT PRIMARY KEY,
  trace_id      TEXT,
  kind          TEXT NOT NULL DEFAULT 'other',
  op_label      TEXT,
  op_key        TEXT,
  project_id    TEXT,
  parent_id     TEXT,
  provider      TEXT,
  model         TEXT,
  status        TEXT NOT NULL DEFAULT 'running',
  retry_count   INTEGER NOT NULL DEFAULT 0,
  retry_of      TEXT,
  prompt_text   TEXT,
  output_text   TEXT,
  reasoning_text TEXT,
  error_text    TEXT,
  steps_json    TEXT,
  started_at    INTEGER,
  ended_at      INTEGER,
  duration_ms   INTEGER,
  meta_json     TEXT,
  updated_at    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_llm_logs_time ON llm_call_logs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_llm_logs_proj ON llm_call_logs(project_id, started_at DESC);

-- ============================ 沙雕动画模块（旁路，纯手搓零模型） ============================
-- 依据：《沙雕动画模块-后端设计文档》§4.1（与前端字段 1:1；CHECK 走代码层白名单）
-- 用户登记素材（对应 localStorage shadiao_assets_user）
CREATE TABLE IF NOT EXISTS shadiao_assets (
  asset_id     TEXT PRIMARY KEY,          -- sd_user_<ts>（后端生成，与前端同构）
  category     TEXT NOT NULL,             -- 12 分类 key（代码层白名单校验）
  name         TEXT NOT NULL,
  tags         TEXT NOT NULL DEFAULT '[]',-- JSON 数组
  license      TEXT NOT NULL,             -- cc0/cc-by/free-commercial/free-with-credit/learning-only/self-made
  license_note TEXT NOT NULL DEFAULT '',
  file         TEXT NOT NULL DEFAULT '',  -- shadiao-assets/… 相对路径 或 /file?name=…
  thumb        TEXT NOT NULL DEFAULT '',
  width        INTEGER NOT NULL DEFAULT 0,
  height       INTEGER NOT NULL DEFAULT 0,
  duration     REAL,                      -- 秒（音频/BGM/转场可用；图片 NULL）
  source       TEXT NOT NULL DEFAULT '',
  is_user      INTEGER NOT NULL DEFAULT 1,
  used_count   INTEGER NOT NULL DEFAULT 0, -- 与前端 refreshUsedCount 对齐（离线时前端仍自行维护）
  archived     INTEGER NOT NULL DEFAULT 0, -- V0.2：归档（_migrate_shadiao 幂等补列）
  quality      INTEGER,                   -- V0.2：质量评分 0-5
  hash         TEXT NOT NULL DEFAULT '',  -- V0.2：文件 SHA-256 去重
  parts        TEXT,                      -- JSON 数组 [{part,name,file}]（角色）
  wardrobe     TEXT,                      -- JSON 数组 [{slot,items:[{name,file}]}]
  fx_kit       TEXT,                      -- JSON 数组（特效套件）
  created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

-- 分镜草稿（对应 localStorage shadiao_storyboards）
CREATE TABLE IF NOT EXISTS shadiao_storyboards (
  storyboard_id TEXT PRIMARY KEY,         -- sb_<ts>（与前端同构）
  title        TEXT NOT NULL,
  rows          TEXT NOT NULL DEFAULT '[]', -- JSON 数组，行对象字段见设计文档 §4.2
  active        INTEGER NOT NULL DEFAULT 0, -- 前端 activeId 的持久化（最多 1 行 active）
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now')),
  created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

-- 设置（对应 localStorage shadiao_settings，单行）
CREATE TABLE IF NOT EXISTS shadiao_settings (
  id           INTEGER PRIMARY KEY CHECK (id = 1),
  root_dir     TEXT NOT NULL DEFAULT '',
  default_voice TEXT NOT NULL DEFAULT 'zh-CN-XiaoxiaoNeural',
  cps          REAL NOT NULL DEFAULT 4.5,
  default_dur  REAL NOT NULL DEFAULT 4,
  prefix       TEXT NOT NULL DEFAULT 'sha_',
  ai_mark      INTEGER NOT NULL DEFAULT 1,
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

-- 向导完成度 / 发布勾选 / 收藏（三张小状态表，单行 JSON）
CREATE TABLE IF NOT EXISTS shadiao_state (
  id           INTEGER PRIMARY KEY,
  kind         TEXT NOT NULL UNIQUE,  -- 'pipeline_done' | 'publish_check' | 'favs'（每 kind 一行，id 自增）      -- 'pipeline_done' | 'publish_check' | 'favs'
  payload      TEXT NOT NULL DEFAULT '{}',-- JSON：{steps:{}} / {done:{}} / {ids:[]}
  updated_at   TIMESTAMP DEFAULT (strftime('%s','now'))
);

-- V1.0 渲染任务（《沙雕动画模块-后端设计文档》§6 渲染管线；纯 ffmpeg 拼贴合成）
CREATE TABLE IF NOT EXISTS shadiao_render_tasks (
  render_id     TEXT PRIMARY KEY,          -- rnd_<ts>
  storyboard_id TEXT NOT NULL,
  title         TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
  progress      REAL NOT NULL DEFAULT 0,
  params        TEXT NOT NULL DEFAULT '{}',-- {composition, width, height}
  result_url    TEXT,                      -- /file?name=shadiao/render/<id>.mp4
  error_message TEXT,
  cancel_flag   INTEGER NOT NULL DEFAULT 0,
  width         INTEGER NOT NULL DEFAULT 1920,
  height        INTEGER NOT NULL DEFAULT 1080,
  created_at    TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at    TIMESTAMP DEFAULT (strftime('%s','now')),
  finished_at   TIMESTAMP
);
"""

# SPEC-DEV-001（2026-12-03）：剧本与内容策划模块 v2 三级结构（集→场→台词）。
# 推翻重做决策：与旧 segments/shots 物理隔离，本组表是 v2 唯一写入路径；旧链路零改动。
# 全部 CREATE TABLE IF NOT EXISTS，executescript 幂等，重启安全。
_SCRIPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS script_seasons (
  season_id   TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  "index"     INTEGER NOT NULL DEFAULT 1,
  title       VARCHAR(128),
  target_secs INTEGER NOT NULL DEFAULT 90,
  status      TEXT NOT NULL DEFAULT 'draft',
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS script_episodes (
  episode_id  TEXT PRIMARY KEY,
  season_id   TEXT NOT NULL REFERENCES script_seasons(season_id),
  "index"     INTEGER NOT NULL,
  title       VARCHAR(128),
  one_line    TEXT,
  goal        TEXT,
  hook_open   TEXT,
  hook_mid    TEXT,
  hook_end    TEXT,
  status      TEXT NOT NULL DEFAULT 'draft'
              CHECK (status IN ('draft','confirmed','locked','delivered','dropped')),
  locked      INTEGER NOT NULL DEFAULT 0,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_ep_season ON script_episodes(season_id, "index");

CREATE TABLE IF NOT EXISTS script_scenes (
  scene_id    TEXT PRIMARY KEY,
  episode_id  TEXT NOT NULL REFERENCES script_episodes(episode_id),
  "index"     INTEGER NOT NULL,
  int_ext     TEXT CHECK (int_ext IN ('INT','EXT','INT/EXT')),
  location    VARCHAR(128),
  time_weather VARCHAR(64),
  action      TEXT,
  beat        TEXT,
  status      TEXT NOT NULL DEFAULT 'draft'
              CHECK (status IN ('draft','edited','confirmed','dropped')),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_sc_ep ON script_scenes(episode_id, "index");

CREATE TABLE IF NOT EXISTS script_characters (
  character_id TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  name        VARCHAR(64) NOT NULL,
  summary     TEXT,
  asset_id    TEXT,
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','dropped')),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_char_proj ON script_characters(project_id);

CREATE TABLE IF NOT EXISTS script_lines (
  line_id     TEXT PRIMARY KEY,
  scene_id    TEXT NOT NULL REFERENCES script_scenes(scene_id),
  "index"     INTEGER NOT NULL,
  character_id TEXT REFERENCES script_characters(character_id),
  kind        TEXT NOT NULL DEFAULT 'dialogue'
              CHECK (kind IN ('dialogue','narration','voiceover','inner')),
  text        TEXT NOT NULL,
  voice_id    TEXT,
  emotion     VARCHAR(32),
  est_secs    REAL,
  status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','confirmed','dropped')),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_ln_scene ON script_lines(scene_id, "index");

CREATE TABLE IF NOT EXISTS script_bios (
  character_id TEXT PRIMARY KEY REFERENCES script_characters(character_id),
  positioning TEXT,
  life_story  TEXT,
  motivation  TEXT,
  fear        TEXT,
  arc_start   TEXT,
  arc_turn    TEXT,
  arc_end     TEXT,
  catchphrase TEXT,
  speech_style TEXT,
  status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','locked')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);

CREATE TABLE IF NOT EXISTS script_relations (
  relation_id TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  from_char   TEXT NOT NULL REFERENCES script_characters(character_id),
  to_char     TEXT NOT NULL REFERENCES script_characters(character_id),
  rel_type    TEXT NOT NULL,
  visibility  TEXT NOT NULL DEFAULT 'open' CHECK (visibility IN ('open','secret')),
  note        TEXT,
  start_scene_id TEXT REFERENCES script_scenes(scene_id),
  status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','ended','dropped')),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_rel_proj ON script_relations(project_id);

CREATE TABLE IF NOT EXISTS script_events (
  event_id    TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  chapter_no  INTEGER NOT NULL,
  chapter_ref TEXT,
  event_desc  TEXT NOT NULL,
  consequence TEXT,
  characters  TEXT NOT NULL DEFAULT '[]',
  emotion     TEXT,
  est_secs    REAL,
  adapt_status TEXT NOT NULL DEFAULT 'unadapted'
              CHECK (adapt_status IN ('unadapted','partial','adapted','dropped')),
  drop_reason TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_ev_proj ON script_events(project_id, chapter_no);

CREATE TABLE IF NOT EXISTS script_setups (
  setup_id    TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  description TEXT NOT NULL,
  plant_scene_id  TEXT REFERENCES script_scenes(scene_id),
  payoff_scene_id TEXT REFERENCES script_scenes(scene_id),
  status      TEXT NOT NULL DEFAULT 'unpaid' CHECK (status IN ('unpaid','paid','dropped'))
);

CREATE TABLE IF NOT EXISTS script_versions (
  version_id  TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  label       VARCHAR(128) NOT NULL,
  note        TEXT,
  author      TEXT NOT NULL DEFAULT 'local',
  parent_id   TEXT REFERENCES script_versions(version_id),
  snapshot_ref TEXT NOT NULL,
  diff_summary TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_ver_proj ON script_versions(project_id, created_at);

CREATE TABLE IF NOT EXISTS script_review_notes (
  note_id     TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  kind        TEXT NOT NULL CHECK (kind IN ('logic','character','setup','timeline')),
  severity    TEXT NOT NULL DEFAULT 'warn' CHECK (severity IN ('info','warn','error')),
  episode_id  TEXT,
  scene_id    TEXT,
  line_id     TEXT,
  problem     TEXT NOT NULL,
  suggestion  TEXT,
  status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','accepted','dismissed')),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);

-- ===== 03 分镜与导演控制（SPEC-DEV-003 T1）=====
-- 镜是最小生成单元。旧 shots 表挂在已废弃的 segments 上（决策 1），此处为 v2 重建，
-- 挂 script_scenes；两者不并存，旧表只读归档。
CREATE TABLE IF NOT EXISTS script_shots (
  shot_id     TEXT PRIMARY KEY,
  scene_id    TEXT NOT NULL REFERENCES script_scenes(scene_id),
  "index"     INTEGER NOT NULL,
  -- 叙事
  purpose     TEXT,
  duration_ms INTEGER NOT NULL DEFAULT 3000 CHECK (duration_ms > 0),
  line_id     TEXT REFERENCES script_lines(line_id),
  mood        VARCHAR(64),
  -- 画面
  shot_size   TEXT CHECK (shot_size IN
              ('extreme_wide','wide','medium','medium_close','close','extreme_close','ots','pov')),
  composition VARCHAR(64),
  focal_length VARCHAR(16),
  dof         VARCHAR(16),
  lighting    VARCHAR(64),
  -- 镜头运动
  camera_move TEXT CHECK (camera_move IN
              ('fixed','pan','tilt','dolly','track','handheld','crane','zoom')),
  move_dir    VARCHAR(16),
  camera_pos  VARCHAR(64),
  -- 场景与参考
  scene_variant VARCHAR(64),
  ref_count   INTEGER NOT NULL DEFAULT 0,
  -- 生成配方（配方实体在 04 模块细化，这里先存真正被生成读取的三列）
  model_name  VARCHAR(64),
  seed        TEXT,
  strength    REAL,
  cost_est    REAL NOT NULL DEFAULT 0,
  -- 状态
  qc_status   TEXT NOT NULL DEFAULT 'pending'
              CHECK (qc_status IN ('pending','pass','warn','fail')),
  qc_note     TEXT,
  status      TEXT NOT NULL DEFAULT 'draft'
              CHECK (status IN ('draft','ready','generating','done','dropped')),
  locked      INTEGER NOT NULL DEFAULT 0,
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_script_shot_scene ON script_shots(scene_id, "index");

-- 出场角色用关联表，不把 id 列表塞进 TEXT（项目红线：数据落真实列）
CREATE TABLE IF NOT EXISTS script_shot_characters (
  shot_id      TEXT NOT NULL REFERENCES script_shots(shot_id),
  character_id TEXT NOT NULL REFERENCES script_characters(character_id),
  costume_id   TEXT,
  expression   VARCHAR(32),
  pose         VARCHAR(32),
  PRIMARY KEY (shot_id, character_id)
);
CREATE INDEX IF NOT EXISTS idx_script_shotchar_char ON script_shot_characters(character_id);

-- ===== 02 资产与一致性管理（SPEC-DEV-002 T1）=====
-- 与 01 的分工：script_characters 是「叙事里的角色」，project_assets 是「要生成的形象」。
-- 两者通过 script_characters.asset_id 关联，不是同一张表（剧本角色可以还没定形象）。
-- 表名用 project_assets 而非 assets：旧链路已有 user_id 维度的 assets 表（db.py 早期定义），
-- 直接复用会因列差异导致建索引失败，也违反「新旧两套概念不得混用」。
CREATE TABLE IF NOT EXISTS project_assets (
  asset_id    TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  type        TEXT NOT NULL CHECK (type IN ('role','scene','prop','crowd','portrait')),
  name        VARCHAR(128) NOT NULL,
  role_type   TEXT CHECK (role_type IN ('protagonist','supporting','antagonist')),
  summary     TEXT,
  rating      TEXT NOT NULL DEFAULT 'B' CHECK (rating IN ('S','A','B','C')),
  status      TEXT NOT NULL DEFAULT 'draft'
              CHECK (status IN ('draft','ready','needs_fix','archived')),
  source      VARCHAR(32),           -- 自制 / 团队库 / 人像库
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_passets_proj ON project_assets(project_id, type);

-- 造型：一个角色可有多套外观，参考图与身份向量都挂在造型上（不是角色上）
CREATE TABLE IF NOT EXISTS asset_looks (
  look_id       TEXT PRIMARY KEY,
  asset_id      TEXT NOT NULL REFERENCES project_assets(asset_id),
  name          VARCHAR(64) NOT NULL,
  costume       VARCHAR(128),
  hair          VARCHAR(128),
  accessory     VARCHAR(128),
  makeup        VARCHAR(128),
  consistency   TEXT,                -- 一致句：生成时必带的外观描述
  ep_from       INTEGER,
  ep_to         INTEGER,
  is_default    INTEGER NOT NULL DEFAULT 0,
  status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  created_at    TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at    TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_looks_asset ON asset_looks(asset_id);

-- 参考图：每个造型/场景按「图类」占位，完成度就是这六类齐不齐
CREATE TABLE IF NOT EXISTS asset_refs (
  ref_id      TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES project_assets(asset_id),
  look_id     TEXT REFERENCES asset_looks(look_id),
  kind        TEXT NOT NULL CHECK (kind IN
              ('base','still','front','side','back','turnaround','headless','grid','panorama')),
  file_path   TEXT,
  locked      INTEGER NOT NULL DEFAULT 0,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_refs_look ON asset_refs(look_id);
CREATE INDEX IF NOT EXISTS idx_refs_asset ON asset_refs(asset_id);

-- B2 表情项：一个角色有哪些表情可用，强度提示给生成端当锚点
CREATE TABLE IF NOT EXISTS asset_expressions (
  expr_id     TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES project_assets(asset_id),
  name        VARCHAR(64) NOT NULL,          -- 「压抑」「骤变」「讥讽」
  intensity   VARCHAR(32),                  -- 强/中/弱，生成时的影响权重
  ref_path    TEXT,                         -- 表情参考图，可与造型参考图共用路径
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_expr_asset ON asset_expressions(asset_id);

-- B3 姿态项：骨骼预设名指向 shadiao FK 引擎，或一张参考图二选一。
-- 表名用 role_poses：旧链路已有 asset_poses（挂 asset_stages），IF NOT EXISTS 会静默跳过
CREATE TABLE IF NOT EXISTS role_poses (
  pose_id     TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES project_assets(asset_id),
  name        VARCHAR(64) NOT NULL,
  rig_preset  VARCHAR(64),                  -- FK 预设名（idle/wave/walk/…）
  ref_path    TEXT,                         -- 或参考图，与 rig_preset 至少有一个
  -- 适用景别用真实布尔列，不塞 JSON blob（项目红线：玩家/业务数据不得进通用 JSON）
  fit_wide    INTEGER NOT NULL DEFAULT 1,
  fit_medium  INTEGER NOT NULL DEFAULT 1,
  fit_close   INTEGER NOT NULL DEFAULT 1,
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_role_pose_asset ON role_poses(asset_id);

-- B4 签名特征：角色身上「每次都必须对」的特征，required=1 的会在分镜预检里逐镜检查
CREATE TABLE IF NOT EXISTS asset_signatures (
  sig_id      TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES project_assets(asset_id),
  name        VARCHAR(64) NOT NULL,          -- 「左眉断口」「玉佩」
  location    VARCHAR(64),                  -- 「左眉尾」「腰间」
  closeup_path TEXT,                        -- 特写图
  required    INTEGER NOT NULL DEFAULT 1,   -- 必检标记
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_sig_asset ON asset_signatures(asset_id);

-- ===== C1/C3 场景空间与机位（SPEC-DEV-002）=====
-- 一张布局归属一个场景资产（project_assets.type='scene'）。
-- 坐标用 REAL 真实列而不是 JSON blob；0..1 归一化，画布尺寸变化不丢位置。
CREATE TABLE IF NOT EXISTS scene_layouts (
  layout_id   TEXT PRIMARY KEY,
  asset_id    TEXT NOT NULL REFERENCES project_assets(asset_id),
  name        VARCHAR(64) NOT NULL DEFAULT '主布局',
  width_m     REAL,                         -- 实际空间宽/高（米），用于计算机位距离
  height_m    REAL,
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_layout_asset ON scene_layouts(asset_id);

-- 固定元素与站位：门窗/家具/道具位/角色常规站位
CREATE TABLE IF NOT EXISTS layout_marks (
  mark_id     TEXT PRIMARY KEY,
  layout_id   TEXT NOT NULL REFERENCES scene_layouts(layout_id),
  kind        TEXT NOT NULL CHECK (kind IN ('door','window','furniture','prop','stand','wall')),
  name        VARCHAR(64) NOT NULL,
  x           REAL NOT NULL,                -- 0..1 归一化坐标
  y           REAL NOT NULL,
  w           REAL NOT NULL DEFAULT 0.08,   -- 归一化尺寸
  h           REAL NOT NULL DEFAULT 0.08,
  immutable   INTEGER NOT NULL DEFAULT 0,   -- 不可变约束：门窗墙等，生成时不能挪
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_mark_layout ON layout_marks(layout_id);

-- 机位：C3 正反打参考，供 03 分镜直接选用（替代导演台按索引硬编码的假位置）
CREATE TABLE IF NOT EXISTS camera_spots (
  spot_id     TEXT PRIMARY KEY,
  layout_id   TEXT NOT NULL REFERENCES scene_layouts(layout_id),
  name        VARCHAR(64) NOT NULL,          -- 「正门反打」「窗侧近景」
  x           REAL NOT NULL,
  y           REAL NOT NULL,
  angle       REAL NOT NULL DEFAULT 0,       -- 朝向角度（度，0=向右）
  shot_size   TEXT CHECK (shot_size IN
              ('extreme_wide','wide','medium','medium_close','close','extreme_close','ots','pov')),
  ref_path    TEXT,                         -- 该机位视角参考图
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_spot_layout ON camera_spots(layout_id);

-- ===== 04 生成中心（SPEC-DEV-004 T1）=====
-- 与旧 generation_tasks 的区别：旧表挂废弃的 segments（决策 1），本表挂 script_shots。
-- 硬规则（04 §7）：未人工确认不得进入运行；失败与重试同样计入成本。
CREATE TABLE IF NOT EXISTS shot_generation_tasks (
  task_id       TEXT PRIMARY KEY,
  shot_id       TEXT NOT NULL REFERENCES script_shots(shot_id),
  project_id    TEXT NOT NULL REFERENCES projects(project_id),
  -- 配方快照：确认那一刻锁死，之后改造型/机位不影响已提交任务
  recipe_snapshot TEXT,                    -- 可读文案摘要（非业务真源，真源在下列真实列）
  model_name    VARCHAR(64) NOT NULL,
  shot_size     VARCHAR(32),
  camera_move   VARCHAR(32),
  camera_pos    VARCHAR(64),
  focal_length  VARCHAR(16),
  seed          TEXT,
  -- 成本（真实列，不用 JSON）
  cost_est      REAL NOT NULL DEFAULT 0,
  cost_spent    REAL NOT NULL DEFAULT 0,   -- 含失败与重试
  -- 状态机：draft(未确认) → confirmed(已确认待排队) → queued → running → qc → done/failed/needs_human
  status        TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft','confirmed','queued','running','qc','done','failed','needs_human','cancelled')),
  priority      INTEGER NOT NULL DEFAULT 0,
  retry_count   INTEGER NOT NULL DEFAULT 0,
  fail_reason   TEXT,
  confirmed_at  TIMESTAMP,
  confirmed_by  VARCHAR(64),
  submitted_at  TIMESTAMP,
  created_at    TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at    TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_gentask_project ON shot_generation_tasks(project_id, status);
CREATE INDEX IF NOT EXISTS idx_gentask_shot ON shot_generation_tasks(shot_id);

-- 成本记录：每次尝试（含失败与重试）都记一条，可复现可审计
CREATE TABLE IF NOT EXISTS gen_cost_records (
  cost_id       TEXT PRIMARY KEY,
  task_id       TEXT NOT NULL REFERENCES shot_generation_tasks(task_id),
  shot_id       TEXT NOT NULL REFERENCES script_shots(shot_id),
  model_name    VARCHAR(64) NOT NULL,
  amount        REAL NOT NULL,
  unit          VARCHAR(16) NOT NULL DEFAULT 'credits',
  is_failed     INTEGER NOT NULL DEFAULT 0,
  note          TEXT,
  created_at    TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_cost_task ON gen_cost_records(task_id);

-- ===== 05 音频与译制（SPEC-DEV-005 T1）=====
-- 硬规则（05 §7）：台词修改不触发任何自动重配；一句台词同一语种只有一条采用音轨；
-- 外部音色必须有来源与授权记录。旧 assets.voice_url 属旧链路，不复用。
CREATE TABLE IF NOT EXISTS audio_voices (
  voice_id    TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  name        VARCHAR(64) NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('preset','clone','upload')),
  language    VARCHAR(16) NOT NULL DEFAULT 'zh',
  gender      VARCHAR(16),
  age_range   VARCHAR(16),
  tags        TEXT,                         -- 声线标签的可读文本（非结构化查询字段）
  sample_path TEXT,
  source      VARCHAR(64),                  -- 来源：内置/用户上传/第三方
  license     VARCHAR(64),                  -- 授权记录，外部音色必填
  status      TEXT NOT NULL DEFAULT 'active'
              CHECK (status IN ('active','pending_license','disabled')),
  bound_asset_id TEXT,                      -- 绑定的剧本角色资产
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_voice_proj ON audio_voices(project_id);

-- 配音条目：一条台词一行；状态 unvoiced → voiced → confirmed / needs_revoice
CREATE TABLE IF NOT EXISTS dub_lines (
  dub_id      TEXT PRIMARY KEY,
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  line_id     TEXT NOT NULL REFERENCES script_lines(line_id),
  scene_id    TEXT NOT NULL REFERENCES script_scenes(scene_id),
  character_id TEXT REFERENCES script_characters(character_id),
  voice_id    TEXT REFERENCES audio_voices(voice_id),
  emotion     VARCHAR(32),
  speed       REAL NOT NULL DEFAULT 1.0,
  pause_ms    INTEGER NOT NULL DEFAULT 0,
  est_secs    REAL,                         -- 从台词同步过来的估算时长（快照）
  status      TEXT NOT NULL DEFAULT 'unvoiced'
              CHECK (status IN ('unvoiced','voiced','confirmed','needs_revoice')),
  note        TEXT,
  created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_dub_proj ON dub_lines(project_id, status);
CREATE INDEX IF NOT EXISTS idx_dub_line ON dub_lines(line_id);

-- 音轨：一个 dub_id 可有多条候选，但只有一条 adopted=1（唯一采用版本）
CREATE TABLE IF NOT EXISTS audio_tracks (
  track_id    TEXT PRIMARY KEY,
  dub_id      TEXT NOT NULL REFERENCES dub_lines(dub_id),
  project_id  TEXT NOT NULL REFERENCES projects(project_id),
  kind        TEXT NOT NULL DEFAULT 'dialogue'
              CHECK (kind IN ('dialogue','narration','music','sfx','ambient')),
  version     INTEGER NOT NULL DEFAULT 1,
  file_path   TEXT,
  duration_ms INTEGER,
  adopted     INTEGER NOT NULL DEFAULT 0,   -- 采用版本唯一
  status      TEXT NOT NULL DEFAULT 'candidate'
              CHECK (status IN ('candidate','adopted','discarded')),
  source      VARCHAR(64),                  -- 生成/上传/导入
  license     VARCHAR(64),
  created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_track_dub ON audio_tracks(dub_id);

-- ===== 06 导出中心（SPEC-DEV-006 T2）=====
-- 导出必须由用户点按钮触发，绝不自动排队（与「禁止自动调用」同源纪律）。
CREATE TABLE IF NOT EXISTS export_jobs (
  job_id        TEXT PRIMARY KEY,
  project_id    TEXT NOT NULL REFERENCES projects(project_id),
  purpose       TEXT NOT NULL DEFAULT 'submission'
                CHECK (purpose IN ('submission','jianying','review','archive')),
  status        TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','done','failed','cancelled')),
  progress      INTEGER NOT NULL DEFAULT 0,
  output_path   TEXT,
  output_bytes  INTEGER,
  duration_ms   INTEGER,
  shot_count    INTEGER NOT NULL DEFAULT 0,
  placeholder_count INTEGER NOT NULL DEFAULT 0,  -- 用占位片顶替的镜数（诚实标记，不假装有素材）
  ai_label      INTEGER NOT NULL DEFAULT 1,      -- G16 AI 生成标识
  fail_reason   TEXT,
  created_at    TIMESTAMP DEFAULT (strftime('%s','now')),
  updated_at    TIMESTAMP DEFAULT (strftime('%s','now'))
);
CREATE INDEX IF NOT EXISTS idx_export_proj ON export_jobs(project_id, status);

-- 丢失项：剪映/专业格式无法映射的能力，导出前如实列出（G11）
CREATE TABLE IF NOT EXISTS export_loss_items (
  loss_id     TEXT PRIMARY KEY,
  job_id      TEXT NOT NULL REFERENCES export_jobs(job_id),
  capability  VARCHAR(64) NOT NULL,
  reason      TEXT
);
CREATE INDEX IF NOT EXISTS idx_loss_job ON export_loss_items(job_id);
"""


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _backfill_image_tasks_type(conn):
    """存量 image_tasks 补 type 列值：按既有特征推断场景，幂等（只处理 type 为空的行）。

    推断优先级：
      1. params.kind == 'comic'                 → comic（漫画创作）
      2. params.kind == 'edit' 或带 params.mode → i2i_<mode>（图生图某模式）
      3. 其余按 source：'online' → t2i_online，否则 t2i_local（文生图本地）

    这样前端历史/回收站就能直接按 type 精确查询，不必再靠 params.kind 兜底过滤
    （2026-09-02：文生图历史曾混入全部漫画 + 图生图任务，根因就是没有 type 列）。
    """
    try:
        rows = conn.execute(
            "SELECT task_id, params, source FROM image_tasks WHERE type IS NULL OR type=''"
        ).fetchall()
    except Exception:
        return
    for r in rows:
        tid = r[0] if not isinstance(r, sqlite3.Row) else r["task_id"]
        raw = r[1] if not isinstance(r, sqlite3.Row) else (r["params"] or "")
        src = r[2] if not isinstance(r, sqlite3.Row) else (r["source"] or "local")
        params = {}
        try:
            params = json.loads(raw) if raw else {}
        except Exception:
            params = {}
        if not isinstance(params, dict):
            params = {}
        kind = params.get("kind")
        mode = params.get("mode")
        if kind == "comic":
            t = "comic"
        elif kind == "edit" or mode:
            t = "i2i_" + (mode or "img2img")
        else:
            t = "t2i_online" if src == "online" else "t2i_local"
        try:
            conn.execute("UPDATE image_tasks SET type=? WHERE task_id=?", (t, tid))
        except Exception:
            pass
    try:
        conn.commit()
    except Exception:
        pass


def _migrate(conn):
    """补齐 AGENT_SPEC_15 所需的 memoir 字段（兼容已存在的库文件）。"""
    alters = [
        # C1/C3：场关联到场景资产（真实列，不塞 JSON）。03 导演台据此取真实机位。
        ("script_scenes", "asset_id TEXT"),
        # 06 导出：镜头产出的视频文件路径。导出按「文件是否真实存在」决定用素材还是占位，
        # 而不是只看字段非空——避免路径失效时把占位当成品。
        ("script_shots", "video_path TEXT"),
        # 06 导出：镜头产出的视频文件路径。导出按「文件是否真实存在」决定用素材还是占位，
        # 而不是只看字段非空——避免路径失效时把占位当成品。
        ("script_shots", "video_path TEXT"),
        ("memoirs", "person_perspective TEXT NOT NULL DEFAULT '第一人称'"),
        ("memoir_chapters", "duration INTEGER NOT NULL DEFAULT 15"),
        ("memoir_chapters", "video_url TEXT"),
        ("memoir_chapters", "status TEXT NOT NULL DEFAULT 'draft'"),
        ("memoir_chapters", "last_task_id TEXT"),
        ("generation_tasks", "next_attempt_at TIMESTAMP"),
        # §09 MEM-04 人物锚点 / MEM-15 四模型独立配置
        ("memoirs", "character_anchors TEXT NOT NULL DEFAULT '{}'"),
        ("memoirs", "character_anchors_locked INTEGER NOT NULL DEFAULT 0"),
        ("memoirs", "model_config TEXT NOT NULL DEFAULT '{}'"),
        # §09 MEM-06 摄影机路径 / MEM-07 灯光方案 / MEM-08 情绪色卡
        ("memoir_chapters", "shot_table_camera_paths TEXT NOT NULL DEFAULT '[]'"),
        ("memoir_chapters", "lighting_scheme TEXT NOT NULL DEFAULT '{}'"),
        ("memoir_chapters", "emotion_palette TEXT NOT NULL DEFAULT '[]'"),
        # §09 STR-03 首帧参数（不直出图）
        ("projects", "first_frame_mode TEXT NOT NULL DEFAULT 'no_output' CHECK (first_frame_mode IN ('no_output','output'))"),
        # 修正：memoir_chapters 缺 updated_at（reorder / patch_chapter 均依赖），补齐以符合表约定
        ("memoir_chapters", "updated_at INTEGER NOT NULL DEFAULT 0"),
        # 修正：memoirs 缺 updated_at（patch_memoir 依赖）；messages 缺 deleted_at（delete_notification 软删依赖）
        ("memoirs", "updated_at INTEGER NOT NULL DEFAULT 0"),
        ("messages", "deleted_at INTEGER"),
        # 修正：templates 缺 updated_at（patch_template 依赖）
        ("templates", "updated_at INTEGER NOT NULL DEFAULT 0"),
        # 修正：shots 缺 image_prompt 列，导致分镜 prompt 保存即丢失
        ("shots", "image_prompt TEXT"),
        # 修正：shots 缺 negative_prompt / setting 列，导致反向提示词与镜头设定保存即丢失（字段补全 #4）
        ("shots", "negative_prompt TEXT"),
        ("shots", "setting TEXT"),
        # Phase 1 全局资产初始化：项目级资产隔离 + 真实上传文件路径
        ("assets", "project_id TEXT"),
        ("assets", "asset_path TEXT"),
        ("assets", "cover_path TEXT"),
        # §08 LOG-01/03：生成任务结构化追踪 id（贯穿任务↔日志，便于链路排查）
        ("generation_tasks", "trace_id TEXT"),
        ("generation_tasks", "task_type TEXT NOT NULL DEFAULT 'video'"),  # 任务类型：video=片段生成 / synth=合成全集 / image / tts
        ("generation_tasks", "name TEXT"),                                 # 任务名（合成全集写「合成全集 - 项目标题」）
        ("generation_logs", "trace_id TEXT"),
        # Phase 4 任务分发与异步AI推理：实时进度 + 外部异步引擎回传关联 id
        ("generation_tasks", "progress REAL DEFAULT 0"),
        ("generation_tasks", "external_id TEXT"),
        # N04/N05 首尾帧锚定（手册 §3.3.4/§3.3.5）：存储前序分镜提取的尾帧路径，供同场景连续分镜作首帧参考
        ("generation_tasks", "last_frame_path TEXT"),
        # 空间站位预规划蓝图（设计逻辑「空间站位预规划」/ §3.4.4）：多人分镜角色相对位置/朝向/视线，
        # 由 ScriptParserAgent(N02) 计算并随 shots 落库，前端站位条可视化；GET 端点 SELECT * 自动带回。
        ("shots", "stage_blueprint TEXT"),
        # DirectorOrb v2（悬浮球化身）所需可观测性字段：全部 ADD COLUMN，向后兼容，无创性。
        # 设计：悬浮球不新增独立检测，只聚合导演 Agent 已有数据，这些列用于承接既有品控/质量结果。
        ("assets", "quality_flags TEXT NOT NULL DEFAULT '{}'"),   # P1 单体质量标记（人脸/角度/姿势/描述）
        ("assets", "color_signature TEXT"),                        # P1 风格一致性（颜色直方图指纹）
        # P1 角色身份系统（身份卡）：服装/发型/体型/一致句（face_vector 已存于 asset_stages）
        ("assets", "outfit TEXT NOT NULL DEFAULT ''"),            # P1 身份卡·服装
        ("assets", "hairstyle TEXT NOT NULL DEFAULT ''"),         # P1 身份卡·发型
        ("assets", "body_type TEXT NOT NULL DEFAULT ''"),         # P1 身份卡·体型
        ("assets", "consistency_sentence TEXT NOT NULL DEFAULT ''"),  # P1 身份卡·一致句（默认生成，可改）
        ("generation_tasks", "face_similarity REAL"),             # P4 品控：人脸相似度(≥0.8 通过)
        ("generation_tasks", "first_frame_match REAL"),           # P4 品控：首尾帧衔接匹配度
        ("generation_tasks", "degrade_reason TEXT"),              # P4 降级原因透出（诚实告知用户）
        ("shots", "recipe_override TEXT NOT NULL DEFAULT '{}'"),  # P3 用户手动配方覆盖(user > style_tags)
        # 导演Agent能力增强 M2（决策点 + 意图翻译产物落库）：generation_tasks 存翻译后的 ComfyUI workflow
        ("generation_tasks", "workflow_json TEXT"),
        ("generation_tasks", "steps_json TEXT"),
        # 五阶段 P1/P2 业务改造（面向 WorkBuddy 设计文档 §3/§4/§7）：
        #   projects.story_text —— P1 剧本面板持久化（设计文档假定已存在，实际缺失，此处补齐）
        ("projects", "story_text TEXT"),
        #   projects.story_version —— 剧本版本号，P1 存剧本+1，P2 锁版本+过期提示
        ("projects", "story_version INTEGER NOT NULL DEFAULT 1"),
        #   assets.status —— 资产就绪状态机（draft→review→ready/failed），P1 导演逐张校验回写
        ("assets", "status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','ready','review','failed'))"),
        #   分镜完整意图（设计文档 §4.2）：动作扩写 + 风格锚点 + 空间构成，P3 直接可用
        ("shots", "action_text TEXT"),
        ("shots", "style_json TEXT"),
        ("shots", "spatial_json TEXT"),
        # 全五阶段业务连贯性（设计文档 §3 / §7）补齐的契约必填列：
        #   assets.prompt —— 角色/场景/道具完整提示词（沿用 description 兼容，新增独立 prompt 列）
        ("assets", "prompt TEXT"),
        #   projects.detailed_story —— P1 扩写产物：设定总表 + 分场描述 JSON（P2 直接引用，禁止重选文件）
        ("projects", "detailed_story TEXT"),
        #   shots.status —— 分镜就绪状态机（draft/ready），P3 直接消费 ready 分镜
        ("shots", "status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','ready'))"),
        # 文生图实时进度详情（阶段/节点/模型/显存/耗时），前台详细进度展示
        ("image_tasks", "progress_detail TEXT"),
        # 文生图回收站软删除：deleted_at 非空 = 已删除（进回收站），历史列表默认过滤
        ("image_tasks", "deleted_at TIMESTAMP"),
        ("image_tasks", "source TEXT NOT NULL DEFAULT 'local'"),
        # 分镜编排「生成模型 / 生成引擎」保存：routers.patch_project 会写
        # projects.ai_model / projects.engine，但历史库（如 _work_snapshot.db）的
        # projects 表从未建过这两列 → 用户选完模型点保存即 500
        # "no such column: ai_model"（2026-08-29 实测复现，日志 4 次 500）。
        ("projects", "ai_model TEXT"),
        ("projects", "engine TEXT"),
        # 推理监控重构 & 批量生图下发（docs/推理监控重构与批量生图下发_设计文档.md §5.0）
        #   batch_id  = 批量计划 id（监控页按计划折叠成一行 + 进度聚合端点按此查）
        #   batch_name= 冗余计划名（列表行直接显示，免解析 params JSON）
        ("image_tasks", "batch_id TEXT"),
        ("image_tasks", "batch_name TEXT"),
        #   幂等键：必须独立列。放 params 内会导致判重用 json_extract 全表扫（与 D2 裁决一致）
        ("image_tasks", "client_token TEXT"),
    # P1 角色音色持久化（2026-09-18）：assets.voice_url 存 /file?name= 音频 URL，供角色卡弹窗回显与 P4 配音
    ("assets", "voice_url TEXT NOT NULL DEFAULT ''"),
    # SPEC-DEV-001（2026-12-03）：v2/legacy 判定列——推翻重做决策 1 的唯一真源。
    # 默认 'v2'：新建项目与空项目直接走新结构；存量含旧分场(segments)数据的项目
    # 由 _migrate 末尾的幂等 UPDATE 显式置 'legacy'（只读归档）。
    ("projects", "content_structure TEXT NOT NULL DEFAULT 'v2'"),
]
    for tbl, col_def in alters:
        col = col_def.split(" ", 1)[0]
        try:
            conn.execute("ALTER TABLE %s ADD COLUMN %s" % (tbl, col_def))
        except Exception:
            # 列已存在（SQLite 不支持 IF NOT EXISTS），忽略
            pass
    # SPEC-DEV-001（2026-12-03）：存量项目 v2/legacy 判定（幂等）。
    # 含旧分场(segments)数据的项目置 'legacy'（只读归档，不做自动结构转换）；
    # 空旧项目与新建项目保持默认 'v2'。v2 项目冻结旧链路，不会再写 segments，
    # 故该 UPDATE 重跑结果不变。失败不阻断迁移（守卫端还有兜底判定）。
    try:
        conn.execute(
            "UPDATE projects SET content_structure='legacy' WHERE content_structure='v2'"
            " AND EXISTS (SELECT 1 FROM segments WHERE segments.project_id=projects.project_id)"
        )
    except Exception:
        pass
    # 回忆录章节生成任务（与 segment 任务解耦，避免 generation_tasks.segment_id 外键约束）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS memoir_tasks (
             task_id     TEXT PRIMARY KEY,
             memoir_id   TEXT NOT NULL,
             chapter_id  TEXT NOT NULL,
             kind        TEXT NOT NULL,
             status      TEXT NOT NULL DEFAULT 'queued',
             result_url  TEXT,
             error_message TEXT,
             pre_auth_id TEXT,
             cost_credits INTEGER,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
             finished_at TIMESTAMP
           )"""
    )
    # 文生图独立任务队列（与视频 generation_tasks 解耦，无 segment 外键依赖）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS image_tasks (
             task_id      TEXT PRIMARY KEY,
             prompt       TEXT NOT NULL,
             negative_prompt TEXT,
             params       TEXT,
             status       TEXT NOT NULL DEFAULT 'queued'
                           CHECK (status IN ('queued','running','succeeded','failed','cancelled','retrying')),
             progress     INTEGER NOT NULL DEFAULT 0,
             result       TEXT,
             error_message TEXT,
             pre_auth_id  TEXT,
             cost_credits INTEGER,
             priority     INTEGER NOT NULL DEFAULT 0,
             retry_count  INTEGER NOT NULL DEFAULT 0,
             next_attempt_at TIMESTAMP,
             started_at   TIMESTAMP,
             finished_at  TIMESTAMP,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             progress_detail TEXT,
             deleted_at   TIMESTAMP,
             source       TEXT NOT NULL DEFAULT 'local',
             type         TEXT
             )"""
    )
    # 补 type：生图结果按「页面页签 / 场景」区分，供历史与回收站按页签精确查询。
    # 取值：t2i_local（文生图·本地）/ t2i_online（文生图·在线）/ comic（漫画创作）
    #      / i2i_<mode>（图生图各模式，如 i2i_upscale / i2i_inpaint …）
    # 旧库无此列，故幂等补列并对存量数据按既有特征回填（见 _backfill_image_tasks_type）。
    try:
        conn.execute("ALTER TABLE image_tasks ADD COLUMN type TEXT")
    except Exception:
        pass  # 列已存在（SQLite 不支持 IF NOT EXISTS），忽略
    try:
        _backfill_image_tasks_type(conn)
    except Exception:
        pass
    # 旧库幂等补列：image_tasks 在 _migrate 的 alters 列表之前创建，此处补列以保证既有库也有 progress_detail
    try:
        conn.execute("ALTER TABLE image_tasks ADD COLUMN progress_detail TEXT")
    except Exception:
        pass  # 列已存在（SQLite 不支持 IF NOT EXISTS），忽略
    # 补 progress_msg：图生图/编辑异步任务的实时进度文案（与 progress 数值列互补）
    try:
        conn.execute("ALTER TABLE image_tasks ADD COLUMN progress_msg TEXT")
    except Exception:
        pass
    # 批量生图下发：计划归属 / 幂等键 的补列（幂等，历史库自动补齐）
    for _col in ("batch_id TEXT", "batch_name TEXT", "client_token TEXT"):
        try:
            conn.execute("ALTER TABLE image_tasks ADD COLUMN %s" % _col)
        except Exception:
            pass
    # 批量聚合查询与幂等判定都按这两列过滤 → 建索引避免全表扫（CREATE IF NOT EXISTS 幂等）
    for _idx_sql in (
        "CREATE INDEX IF NOT EXISTS idx_image_tasks_batch ON image_tasks(batch_id)",
        "CREATE INDEX IF NOT EXISTS idx_image_tasks_ctoken ON image_tasks(client_token)",
    ):
        try:
            conn.execute(_idx_sql)
        except Exception:
            pass
    # 迁移：image_tasks CHECK 约束补 'retrying'（修复 Worker 重试时 DB 约束冲突）
    # 根因：handle_retry 对 image_tasks 写 status='retrying'，但原 CHECK 不含该值
    try:
        cur = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='image_tasks'").fetchone()
        if cur and "'retrying'" not in (cur[0] or ""):
            # 清理上次迁移可能残留的半成品表。原实现未清理：残留 image_tasks_new 后，
            # IF NOT EXISTS 跳过建表，INSERT 列不匹配（缺 deleted_at）反复失败，
            # 异常被 except 吞掉，导致 image_tasks 的 CHECK 永远停留在旧 5 值状态。
            conn.execute("DROP TABLE IF EXISTS image_tasks_new")
            conn.execute("""
                CREATE TABLE image_tasks_new (
                    task_id      TEXT PRIMARY KEY,
                    prompt       TEXT NOT NULL,
                    negative_prompt TEXT,
                    params       TEXT,
                    status       TEXT NOT NULL DEFAULT 'queued'
                                  CHECK (status IN ('queued','running','succeeded','failed','cancelled','retrying')),
                    progress     INTEGER NOT NULL DEFAULT 0,
                    result       TEXT,
                    error_message TEXT,
                    pre_auth_id  TEXT,
                    cost_credits INTEGER,
                    priority     INTEGER NOT NULL DEFAULT 0,
                    retry_count  INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TIMESTAMP,
                    started_at   TIMESTAMP,
                    finished_at  TIMESTAMP,
                    created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
                    progress_detail TEXT,
                    deleted_at   TIMESTAMP
                )
            """)
            cols = [r[1] for r in conn.execute("PRAGMA table_info(image_tasks)").fetchall()]
            col_str = ", ".join(cols)
            conn.execute("INSERT INTO image_tasks_new (%s) SELECT %s FROM image_tasks" % (col_str, col_str))
            conn.execute("DROP TABLE image_tasks")
            conn.execute("ALTER TABLE image_tasks_new RENAME TO image_tasks")
    except Exception:
        pass
    # 文生图任务来源标记：online=在线生成，local=本地文生图，comic=漫画创作。
    # 迁移历史数据：按 params.kind 标 source，其余（无 kind，即本地文生图）标为 local。
    try:
        conn.execute("UPDATE image_tasks SET source='online' WHERE params LIKE '%\"kind\": \"online\"%'")
        conn.execute("UPDATE image_tasks SET source='comic' WHERE params LIKE '%\"kind\": \"comic\"%' AND (source IS NULL OR source='')")
        conn.execute("UPDATE image_tasks SET source='local' WHERE (source IS NULL OR source='') AND params NOT LIKE '%\"kind\": \"online\"%' AND params NOT LIKE '%\"kind\": \"comic\"%'")
        conn.commit()
    except Exception:
        pass
    # Phase 1 角色多姿势（KB §02 character_poses）：每个年龄阶段下的多角度参考照，
    # 供 IP-Adapter/ControlNet 三股流绑定使用。stage_id 级联删除由应用层保证。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS asset_poses (
             pose_id      TEXT PRIMARY KEY,
             stage_id     TEXT NOT NULL REFERENCES asset_stages(stage_id) ON DELETE CASCADE,
             asset_id     TEXT NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
             pose_name    TEXT NOT NULL DEFAULT 'front' CHECK (pose_name IN ('front','side','back','full_body','custom')),
             reference_image_url TEXT NOT NULL DEFAULT '',
             selected     INTEGER NOT NULL DEFAULT 0,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_poses_stage ON asset_poses(stage_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_poses_asset ON asset_poses(asset_id)"
    )
    # P1 Lock-Then-Animate 参考图集（2026-09-17 改为链式生成）：
    # 基础设定图(standard_portrait) → 定妆照(styling) → 四视图(front_half/front_full/side_full/back_full)
    # → 本地拼接总览图(overview，非模型产物)。每张带 512 维向量（face_vector，base64 文本）。
    # ref_kind 不再用 CHECK 枚举硬编码——新增类型就得重建表，代价高；改为写入前由
    # features/reference_set.REF_KINDS 校验（REDUN-03：输入先 schema 校验）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS asset_reference_set (
             ref_id       TEXT PRIMARY KEY,
             asset_id     TEXT NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
             ref_kind     TEXT NOT NULL,
             image_url    TEXT NOT NULL DEFAULT '',
             face_vector  TEXT,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_refset_asset ON asset_reference_set(asset_id)"
    )
    # 旧库仍带 5 值 CHECK（standard_portrait/front/three_quarter/expression/full_body）
    # → 重建表解除，否则新类型插入会被 SQLite 拒绝。
    _migrate_asset_reference_set_free_kind(conn)
    # 五阶段 P1·3.3 一键生成参考图队列（智能并行 ≤5）：持久化任务队列（刷新不丢）。
    # 与 generation_tasks 解耦——后者 segment_id 为 NOT NULL 外键，承载不了资产级参考图任务；
    # 本表 assets 外键级联，status 状态机与 assets.status 对齐（queued→running→review→succeeded/failed）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS asset_ref_tasks (
             task_id     TEXT PRIMARY KEY,
             asset_id    TEXT NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
             project_id  TEXT NOT NULL,
             status      TEXT NOT NULL DEFAULT 'queued'
                           CHECK (status IN ('queued','running','succeeded','failed','cancelled','review')),
             progress    REAL DEFAULT 0,
             parallelism INTEGER NOT NULL DEFAULT 1,
             retry_count INTEGER NOT NULL DEFAULT 0,
             result_summary TEXT,
             error_message TEXT,
             ref_set_json TEXT,
             render_plan TEXT,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
             started_at  TIMESTAMP,
             finished_at TIMESTAMP,
             updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ref_tasks_asset ON asset_ref_tasks(asset_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ref_tasks_project ON asset_ref_tasks(project_id)"
    )
    # 幂等补列：已存在的旧库补 render_plan（本次实际使用的模板/模型/节点/参数快照，
    # 供前台刷新后仍可视化后台生成过程；WS meta 是瞬时的，此处是持久化面）。
    try:
        conn.execute("ALTER TABLE asset_ref_tasks ADD COLUMN render_plan TEXT")
    except Exception:
        pass  # 列已存在（SQLite 不支持 IF NOT EXISTS），忽略
    # 幂等补列：生成引擎 engine（local=本地 ComfyUI / online=在线模型，缺省 local 兼容旧任务）
    # 与 img_cfg（在线引擎的 provider/model 等 JSON，不含 apiKey——key 消费时从设置补全）。
    try:
        conn.execute("ALTER TABLE asset_ref_tasks ADD COLUMN engine TEXT DEFAULT 'local'")
    except Exception:
        pass  # 列已存在，忽略
    try:
        conn.execute("ALTER TABLE asset_ref_tasks ADD COLUMN img_cfg TEXT")
    except Exception:
        pass  # 列已存在，忽略
    # P1 M1 独立身份卡表（手册 §4，独立于 assets 四列，杜绝"四列散落 assets"的审计返工）。
    # face_vector 取 base64 TEXT（与 asset_stages.face_vector 一致，便于 JSON 安全序列化；
    # 手册写 BLOB，此处用 base64 TEXT 是同一数据的可序列化等价形态，已据手册 §0.2 落地）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS identity_card (
             asset_id   TEXT PRIMARY KEY REFERENCES assets(asset_id) ON DELETE CASCADE,
             face_vector TEXT,
             outfit     TEXT NOT NULL DEFAULT '',
             hairstyle  TEXT NOT NULL DEFAULT '',
             body_type  TEXT NOT NULL DEFAULT '',
             consistency_sentence TEXT NOT NULL DEFAULT '',
             age        TEXT NOT NULL DEFAULT '',
             gender     TEXT NOT NULL DEFAULT '',
             face_features TEXT NOT NULL DEFAULT ''
           )"""
    )
    # 身份卡扩展三列（年龄/性别/面部特征）：P1 提取即锁定角色身份硬属性，
    # 根治「生图把中学生画成中年/老人」这类形象漂移（用户实测痛点）。
    # 旧库增量补列：ALTER 幂等（列已存在会抛错，忽略即可）。
    # assets 同步补列，保证 save_identity_card 的「identity_card → assets 镜像」
    # 链路不因目标表缺列而中断。
    for _tbl in ("identity_card", "assets"):
        for _col in ("age", "gender", "face_features"):
            try:
                conn.execute(
                    "ALTER TABLE %s ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % (_tbl, _col))
            except Exception:
                pass  # 列已存在，忽略
    # P1 M2 独立标准肖像表（手册 §4，独立于 asset_reference_set 的 ref_kind 混用）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS standard_portrait (
             asset_id   TEXT PRIMARY KEY REFERENCES assets(asset_id) ON DELETE CASCADE,
             image_path TEXT NOT NULL DEFAULT '',
             created_at TEXT
           )"""
    )
    # 回填（幂等，仅写入尚不存在的行）：identity_card ← assets 四列（仅 role 资产）；
    # 主阶段 512 维向量 ← asset_stages。standard_portrait ← asset_reference_set(标准肖像)。
    conn.execute(
        "INSERT OR IGNORE INTO identity_card "
        "(asset_id, outfit, hairstyle, body_type, consistency_sentence) "
        "SELECT asset_id, COALESCE(outfit,''), COALESCE(hairstyle,''), "
        "COALESCE(body_type,''), COALESCE(consistency_sentence,'') "
        "FROM assets WHERE type='role'"
    )
    conn.execute(
        "UPDATE identity_card SET face_vector = ("
        "SELECT face_vector FROM asset_stages s WHERE s.asset_id=identity_card.asset_id "
        "ORDER BY s.selected DESC, s.stage_id LIMIT 1) WHERE face_vector IS NULL"
    )
    conn.execute(
        "INSERT OR IGNORE INTO standard_portrait (asset_id, image_path, created_at) "
        "SELECT asset_id, image_url, created_at FROM asset_reference_set "
        "WHERE ref_kind='standard_portrait'"
    )
    # §09 MEM-03 事实锚点（用户对 AI 的硬约束语句）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS memoir_fact_anchors (
             id           TEXT PRIMARY KEY,
             memoir_id    TEXT NOT NULL REFERENCES memoirs(memoir_id) ON DELETE CASCADE,
             anchor_type  TEXT NOT NULL
                           CHECK (anchor_type IN ('event','relation','date','location','other')),
             content      TEXT NOT NULL,
             is_locked    INTEGER NOT NULL DEFAULT 1,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             updated_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             deleted_at   TIMESTAMP
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mfa_memoir ON memoir_fact_anchors(memoir_id)"
    )
    # §09 API-06 用户反馈
    conn.execute(
        """CREATE TABLE IF NOT EXISTS feedbacks (
             id           TEXT PRIMARY KEY,
             user_id      TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
             type         TEXT NOT NULL
                           CHECK (type IN ('bug','feature','question','other')),
             title        VARCHAR(100) NOT NULL,
             content      TEXT NOT NULL,
             attachments  TEXT NOT NULL DEFAULT '[]',
             contact_email VARCHAR(255),
             status       TEXT NOT NULL DEFAULT 'open'
                           CHECK (status IN ('open','triaged','in_progress','resolved','closed')),
             created_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             updated_at   TIMESTAMP DEFAULT (strftime('%s','now')),
             deleted_at   TIMESTAMP
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_feedbacks_user ON feedbacks(user_id)"
    )
    # 业务模块版本管理器（服务/模块 灰度开关 + 版本快照/回退）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS module_versions (
             id           TEXT PRIMARY KEY,
             module_key   TEXT NOT NULL,
             version      TEXT NOT NULL,
             note         TEXT,
             snapshot_path TEXT,
             is_current   INTEGER NOT NULL DEFAULT 0,
             created_at   INTEGER NOT NULL DEFAULT 0
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mv_key ON module_versions(module_key)"
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS module_flags (
             module_key   TEXT PRIMARY KEY,
             enabled      INTEGER NOT NULL DEFAULT 1,
             updated_at   INTEGER NOT NULL DEFAULT 0
           )"""
    )
    # DirectorOrb v2 灰度开关：默认开启（enabled=1）。
    # 验收要求（P0-P4 验收问题反馈·问题1）：悬浮球三卡（P0 M6）须默认可用，不得被灰度挡住。
    # 前端导航守卫 + orb 接口均依赖 get_flags()（module_manager.get_flags 每次读库，无缓存）。
    try:
        conn.execute(
            "INSERT OR IGNORE INTO module_flags (module_key, enabled, updated_at) "
            "VALUES ('director_orb_v2', 1, strftime('%s','now'))"
        )
    except Exception:
        pass

    # ---- LoRA 训练模块（手册 §2 / 设计思路 §7）----
    # 两表均 CREATE TABLE IF NOT EXISTS，幂等；状态机 queued→running→succeeded/failed/cancelled（CLOSE-01）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lora_train_tasks (
             id                TEXT PRIMARY KEY,
             project_id       TEXT,
             name             TEXT NOT NULL,
             lora_type        TEXT NOT NULL CHECK (lora_type IN ('character','style')),
             base_model       TEXT,
             trigger_word     TEXT,
             dataset_dir      TEXT,
             caption_status   TEXT NOT NULL DEFAULT 'none'
                               CHECK (caption_status IN ('none','pending','done')),
             params           TEXT,
             status           TEXT NOT NULL DEFAULT 'queued'
                               CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
             progress         REAL DEFAULT 0,
             current_step     INTEGER DEFAULT 0,
             total_steps      INTEGER DEFAULT 0,
             loss_log         TEXT,
             associated_asset_id TEXT,
             trace_id         TEXT,
             created_at       TEXT DEFAULT (strftime('%s','now')),
             updated_at       TEXT DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lora_tasks_status ON lora_train_tasks(status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lora_tasks_project ON lora_train_tasks(project_id)"
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lora_models (
             id                TEXT PRIMARY KEY,
             name             TEXT NOT NULL,
             lora_type        TEXT NOT NULL CHECK (lora_type IN ('character','style')),
             file_path        TEXT NOT NULL,
             trigger_word     TEXT,
             semantic_tags    TEXT NOT NULL DEFAULT '[]',
             associated_asset_id TEXT,
             base_model       TEXT,
             status           TEXT NOT NULL DEFAULT 'active'
                               CHECK (status IN ('active','disabled')),
             created_at       TEXT DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lora_models_status ON lora_models(status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lora_models_asset ON lora_models(associated_asset_id)"
    )

    # 导演Agent能力增强 M2（管家统筹 + 角色卡管线）：决策点表（A 类必须上报 / B 类自主决策）。
    # decision_id 用 uuid4（禁 hash()/random，§9/§11 红线）；category ∈ {A,B}；status ∈ {pending,resolved,skipped}。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS decisions (
             decision_id TEXT PRIMARY KEY,
             project_id  TEXT NOT NULL,
             phase       TEXT NOT NULL,
             category    TEXT NOT NULL CHECK (category IN ('A','B')),
             title       TEXT NOT NULL,
             description TEXT,
             options     TEXT NOT NULL DEFAULT '[]',
             status      TEXT NOT NULL DEFAULT 'pending'
                           CHECK (status IN ('pending','resolved','skipped')),
             answer      TEXT,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now')),
             updated_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_decisions_project ON decisions(project_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_decisions_project_status ON decisions(project_id, status)"
    )

    # 手册 M5 全局风格锚点（遗漏 2 修复）：风格参考图 + 结构化规格，跨分镜/跨项目复用。
    # anchor_id uuid4；reference_image 为风格参考图路径（全局项目级资产）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS style_anchors (
             anchor_id        TEXT PRIMARY KEY,
             project_id       TEXT NOT NULL,
             reference_image  TEXT,
             lighting         TEXT,
             color_temperature INTEGER,
             mood             TEXT,
             created_at       TEXT DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_style_anchors_project ON style_anchors(project_id)"
    )

    # 手册 M2 层3 兜底标注：未知节点进 unclassified_nodes 表，前端手动标注后存库。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS unclassified_nodes (
             node_name  TEXT PRIMARY KEY,
             status     TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','annotated')),
             annotation TEXT
           )"""
    )

    # 手册 M5：projects 表挂接全局风格锚点（跨分镜复用）。幂等 ALTER，列已存在则跳过。
    try:
        _cols = [r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()]
        if "style_anchor_id" not in _cols:
            conn.execute("ALTER TABLE projects ADD COLUMN style_anchor_id TEXT")
    except Exception:
        pass

    # P3 M1 技能库（编排层可插拔）：用户自定义技能持久化；内置技能由 skills/builtin/*.json 提供。
    # 幂等 CREATE TABLE IF NOT EXISTS，无创性（不改动既有表）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS skills (
             skill_id     TEXT PRIMARY KEY,
             name         TEXT NOT NULL,
             intent_template TEXT NOT NULL,
             params       TEXT NOT NULL DEFAULT '{}',
             is_builtin   INTEGER NOT NULL DEFAULT 0,
             user_id      TEXT
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_skills_user ON skills(user_id)"
    )

    # P3 M3 长期记忆 / 资产沉淀（跨项目复用）：角色卡/风格锚点/LoRA 偏好写入后可被新项目推荐导入。
    # type ∈ {character,style,lora}（手册 §3 约束）；payload 存结构化快照（JSON）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS memory (
             memory_id         TEXT PRIMARY KEY,
             type              TEXT NOT NULL
                               CHECK (type IN ('character','style','lora')),
             source_project_id TEXT,
             payload           TEXT NOT NULL DEFAULT '{}',
             user_id           TEXT
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memory_user ON memory(user_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memory_type ON memory(type)"
    )

    # P4 M1 新模型零代码接入：模型声明覆盖层（手工补充语义标签 / 状态）。
    # 幂等 CREATE TABLE IF NOT EXISTS，无创性（不改动既有表 / 端点）。
    # model_id 用 uuid4（禁 hash()/random，§9/§11 红线）；status ∈ {pending,active,disabled}。
    # capabilities / semantic_tags / user_notes 存 JSON 文本（结构化，禁原样存 JSON 不解析）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS model_declarations (
             model_id       TEXT PRIMARY KEY,
             name           TEXT NOT NULL,
             type           TEXT NOT NULL
                           CHECK (type IN ('checkpoint','lora','ipadapter','controlnet','video')),
             node_family    TEXT,
             node_class     TEXT,
             capabilities   TEXT NOT NULL DEFAULT '{}',
             semantic_tags  TEXT NOT NULL DEFAULT '[]',
             user_notes     TEXT NOT NULL DEFAULT '',
             status         TEXT NOT NULL DEFAULT 'pending'
                           CHECK (status IN ('pending','active','disabled')),
             created_at     TEXT DEFAULT (strftime('%s','now')),
             updated_at     TEXT DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_model_decl_name ON model_declarations(name)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_model_decl_status ON model_declarations(status)"
    )

    # 2026-08-09 修正：asset_stages.stage_name 原枚举 CHECK 限制自由/层级命名（如 周岩-青年），迁移移除。
    _migrate_asset_stages_free_stage_name(conn)

    # ==================================================================
    # 创意工坊（Creative Workshop）三张表
    # 依据：《创意工坊·灵感触发详细设计》§三（下游消费）/ §四.3（采纳记录）/ §六（反推审核待办）
    #       《创意工坊·设计思路》§6.2（从图到故事）/ §7（沉淀机制）
    # 全部 CREATE TABLE IF NOT EXISTS —— 幂等，对既有库无创。
    # ==================================================================

    # ① 剧本钩子：剧情卡一键"存为剧本钩子" → 项目剧本/分集骨架素材（§三）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_hooks (
             hook_id      TEXT PRIMARY KEY,
             project_id   TEXT,
             title        TEXT NOT NULL,
             characters   TEXT,
             conflict     TEXT,
             hook         TEXT,
             source_items TEXT,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_creative_hooks_project ON creative_hooks(project_id)"
    )

    # ② 词条审核待办：图反推/润色产新词/灵感回流 的候选词条先进此队列，
    #    审核通过才入正式词库（决策④）；director_verdict 为导演 Agent 预审意见（§六）
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_lexicon_pending (
             pending_id       TEXT PRIMARY KEY,
             zh               TEXT NOT NULL,
             en               TEXT,
             group_name       TEXT,
             source           TEXT,
             source_image     TEXT,
             confidence       REAL DEFAULT 0.5,
             similar_word     TEXT,
             director_verdict TEXT,
             director_note    TEXT,
             status           TEXT NOT NULL DEFAULT 'pending'
                              CHECK (status IN ('pending','approved','rejected','personal')),
             created_at       TIMESTAMP DEFAULT (strftime('%s','now')),
             reviewed_at      TIMESTAMP
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lex_pending_status ON creative_lexicon_pending(status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lex_pending_source ON creative_lexicon_pending(source)"
    )

    # ③ 灵感采纳记录：用户采纳了哪张卡/哪种风格 → 记入偏好（§四.3），
    #    供后续"优先相似风格"个性化推荐消费
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_adoptions (
             adopt_id     TEXT PRIMARY KEY,
             card_type    TEXT NOT NULL,
             card_title   TEXT,
             card_json    TEXT,
             source_items TEXT,
             action       TEXT NOT NULL,
             project_id   TEXT,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_adoptions_type ON creative_adoptions(card_type)"
    )

    # ④ 个人词库（用户私有，不进共享库）：仅本人可见，自动加入组合台候选。
    # 字段说明：scope='negative' 时作为负面词候选；其它为空。
    # is_pinned=1 → 词典浏览置顶可见；只在「我的词条」侧边 tab 列出。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_lexicon_personal (
             pid           TEXT PRIMARY KEY,
             zh            TEXT NOT NULL,
             en            TEXT,
             group_name    TEXT,
             tags          TEXT,
             is_pinned     INTEGER DEFAULT 1,
             use_count     INTEGER DEFAULT 0,
             source        TEXT,
             created_at    TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexpersonal_pinned ON creative_lexicon_personal(is_pinned)"
    )

    # ⑤ 词条使用统计（成功加权排序用，§五·3）：
    #   每次"加入组合台" +1，"采纳" +5，"成功采纳出图" +10。
    #   hashkey 用于去重（同 zh+en+group 当一条累计，threshold 触发词典自动晋升）。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_word_stats (
             hashkey      TEXT PRIMARY KEY,
             zh           TEXT NOT NULL,
             en           TEXT,
             group_name   TEXT,
             add_count    INTEGER DEFAULT 0,
             adopt_count  INTEGER DEFAULT 0,
             success_count INTEGER DEFAULT 0,
             last_used_at TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )

    # ⑥ 词条收藏（细粒度到词，不是卡片级）：任务 7 用。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_word_favorites (
             fav_id       TEXT PRIMARY KEY,
             zh           TEXT NOT NULL,
             en           TEXT,
             group_name   TEXT,
             created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )

    # ⑦ 生成历史（2026-09-05 新增）：每次在线 LLM 生成（灵感触发/看图触发/
    #    从图到故事/AI 润色）不论用户是否采纳都全量落库，供「生成历史」页
    #    查看、载入复用、删除。图片类输入不存 base64 原文（体积大），只存标记。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS creative_gen_history (
             gen_id      TEXT PRIMARY KEY,
             kind        TEXT NOT NULL,
             title       TEXT,
             input_json  TEXT,
             result_json TEXT NOT NULL,
             model       TEXT,
             created_at  TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_gen_history_kind ON creative_gen_history(kind)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_gen_history_created ON creative_gen_history(created_at)"
    )

    # ⑧ 本地任务电量（2026-09-15 新增）：每个本地生成任务（文生图/图生图/工作流/
    #    视频/合成）执行期间的真实资源占用 → 电量。task_id 主键，与任务同生命周期
    #    （任务被清理时同批删除，无需单独 TTL）。source=sampled 为实测积分，
    #    estimated 为存量任务按时长×档位系数的回退估算（绝不混为一谈）。
    #    字段口径见 server/resource_energy.py。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS resource_task_energy (
             task_id       TEXT PRIMARY KEY,
             kind          TEXT NOT NULL DEFAULT 'image',
             source        TEXT NOT NULL DEFAULT 'sampled',
             duration_s    REAL NOT NULL DEFAULT 0,
             wh_total      REAL NOT NULL DEFAULT 0,
             wh_gpu        REAL NOT NULL DEFAULT 0,
             wh_cpu        REAL NOT NULL DEFAULT 0,
             wh_ram        REAL NOT NULL DEFAULT 0,
             avg_power_w   REAL NOT NULL DEFAULT 0,
             gpu_peak_w    REAL NOT NULL DEFAULT 0,
             cpu_peak_pct  REAL NOT NULL DEFAULT 0,
             ram_peak_gb   REAL NOT NULL DEFAULT 0,
             vram_peak_mb  REAL NOT NULL DEFAULT 0,
             samples       INTEGER NOT NULL DEFAULT 0,
             gpu_name      TEXT,
             created_at    TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_energy_created ON resource_task_energy(created_at)"
    )

    # 图生图·提示词反推（two-stage 在线）：每次反推无论是否采用都落库，
    # 供「反推历史」页完整预览与一键引用。源图持久化到 outputs/reverse/<rid>.png，
    # 此处只存路径。draft_* 为阶段1 视觉初稿，final_* 为阶段2 文本润色终稿。
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reverse_prompts (
             rid            TEXT PRIMARY KEY,
             source_image   TEXT,
             draft_prompt   TEXT,
             draft_negative TEXT,
             final_prompt   TEXT,
             final_negative TEXT,
             subject        TEXT,
             composition    TEXT,
             style          TEXT,
             tags           TEXT,
             stage1_model   TEXT,
             stage2_model   TEXT,
             language       TEXT,
             style_preset   TEXT,
             detail         TEXT,
             created_at     TIMESTAMP DEFAULT (strftime('%s','now'))
           )"""
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_reverse_created ON reverse_prompts(created_at)"
    )

    # ==================================================================
    # 灵感创作模块（M1-M4，2026-09-09 新增）
    # 依据：《灵感创作模块·开发手册（面向 WorkBuddy）》§3 数据库迁移
    # 原则（用户 2026-09-09 拍板）：**复用既有表 + 只补缺失表**
    #   · 复用：creative_lexicon_pending（= 手册 tag_reviews 审核队列）
    #           creative_lexicon_personal（我的词库）/ creative_word_favorites（星标）
    #   · 新增：dictionary_tags（正式词库，Agent 侧本地检索必需）
    #           creative_sessions / creative_nodes / creative_records / creative_outputs（M2/M3）
    #           user_recipes / inspiration_collection（M4）
    # ==================================================================
    _ensure_creative_dictionary(conn)
    _ensure_creative_sessions(conn)
    _ensure_creative_roles(conn)
    _ensure_creative_skills(conn)
    _ensure_creative_mcp(conn)
    _migrate_shadiao(conn)


def _migrate_shadiao(conn):
    """沙雕动画模块幂等迁移：V0.2 预留列补列 + 单行种子（settings / state）。"""
    for _col in ("archived INTEGER NOT NULL DEFAULT 0", "quality INTEGER", "hash TEXT NOT NULL DEFAULT ''"):
        try:
            conn.execute("ALTER TABLE shadiao_assets ADD COLUMN %s" % _col)
        except Exception:
            pass  # 列已存在（SQLite 不支持 IF NOT EXISTS），忽略
    try:
        conn.execute("INSERT OR IGNORE INTO shadiao_settings (id) VALUES (1)")
    except Exception:
        pass
    for _kind in ("pipeline_done", "publish_check", "favs"):
        try:
            conn.execute("INSERT OR IGNORE INTO shadiao_state (kind) VALUES (?)", (_kind,))
        except Exception:
            pass
    try:
        conn.commit()
    except Exception:
        pass


def _ensure_creative_sessions(conn):
    """建创作会话四表（M2/M3）：sessions / nodes / records / outputs。"""
    try:
        from creative.sessions import ensure_session_tables
        ensure_session_tables(conn)
    except Exception:
        logger.exception("[creative] creative_sessions ensure failed (non-fatal)")


def _ensure_creative_roles(conn):
    """建 creative_roles 表并灌入内置角色（M1：角色卡重做 + 多角色库）。"""
    try:
        from creative.roles import ensure_role_tables, seed_builtin_roles
        ensure_role_tables(conn)
        stat = seed_builtin_roles(conn)
        if stat.get("seeded"):
            logger.info("[creative] creative_roles seeded: %s", stat)
    except Exception:
        logger.exception("[creative] creative_roles ensure failed (non-fatal)")


def _ensure_creative_skills(conn):
    """建 creative_skills 表并灌入内置技能（M2：Skills 体系）。"""
    try:
        from creative.skills import (ensure_skill_tables, seed_builtin_skills, ensure_builtin_role_bindings)
        ensure_skill_tables(conn)
        stat = seed_builtin_skills(conn)
        if stat.get("seeded"):
            logger.info("[creative] creative_skills seeded: %s", stat)
        ensure_builtin_role_bindings(conn)
    except Exception:
        logger.exception("[creative] creative_skills ensure failed (non-fatal)")


def _ensure_creative_mcp(conn):
    """建 creative_mcp_servers 表（M3：MCP 集成；用户注册制，无内置种子）。"""
    try:
        from creative.mcp import ensure_mcp_tables, seed_builtin_server
        ensure_mcp_tables(conn)
        seed_builtin_server(conn)
    except Exception:
        logger.exception("[creative] creative_mcp_servers ensure failed (non-fatal)")


def _ensure_creative_dictionary(conn):
    """建 `dictionary_tags` 并把既有 21 域 / 1494 条静态词库灌入（幂等）。

    【必须】落库在进程启动的建表阶段完成，避免首次检索才开始灌库导致首屏慢；
    灌库失败不阻断后端启动（仅告警），检索降级为空结果而非 500。
    """
    try:
        from creative.dictionary import ensure_tables, seed_from_lexicon
        ensure_tables(conn)
        stat = seed_from_lexicon(conn)
        if stat.get("inserted"):
            logger.info("[creative] dictionary_tags seeded: %s", stat)
    except Exception:
        logger.exception("[creative] dictionary_tags ensure failed (non-fatal)")


def _migrate_asset_stages_free_stage_name(conn):
    """如果现有 asset_stages 仍带旧枚举 CHECK，则重建表以解除命名限制。"""
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='asset_stages'"
        ).fetchone()
        if not row or not row[0] or "childhood" not in row[0]:
            return  # 已无旧枚举约束（或表不存在）
    except Exception:
        return
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        conn.execute(
            """CREATE TABLE asset_stages_new (
                 stage_id     TEXT PRIMARY KEY,
                 asset_id     TEXT NOT NULL REFERENCES assets(asset_id),
                 stage_name   TEXT NOT NULL,
                 age          INTEGER NOT NULL,
                 reference_image_url TEXT NOT NULL DEFAULT '',
                 face_vector  BLOB,
                 selected     INTEGER NOT NULL DEFAULT 0,
                 created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
               )"""
        )
        conn.execute("INSERT INTO asset_stages_new SELECT * FROM asset_stages")
        conn.execute("DROP TABLE asset_stages")
        conn.execute("ALTER TABLE asset_stages_new RENAME TO asset_stages")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        try:
            conn.execute("PRAGMA foreign_keys=ON")
        except Exception:
            pass


def _migrate_asset_reference_set_free_kind(conn):
    """旧库 asset_reference_set.ref_kind 带 5 值枚举 CHECK → 重建表解除限制。

    2026-09-17：参考图生成由「一次性并行 5 张」改为「基础设定图→定妆照→四视图(图生图链式)
    →本地拼接总览图」，需要 styling/front_half/front_full/side_full/back_full/overview 等新类型。
    沿用 _migrate_asset_stages_free_stage_name 的重建范式，合法性改由代码层 REF_KINDS 校验。
    """
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='asset_reference_set'"
        ).fetchone()
        sql = row[0] if row else ""
    except Exception:
        return
    if not sql or "CHECK" not in sql.upper():
        return  # 已是新版（无 CHECK）或表不存在，无需迁移
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN")
        conn.execute(
            """CREATE TABLE asset_reference_set_new (
                 ref_id       TEXT PRIMARY KEY,
                 asset_id     TEXT NOT NULL REFERENCES assets(asset_id) ON DELETE CASCADE,
                 ref_kind     TEXT NOT NULL,
                 image_url    TEXT NOT NULL DEFAULT '',
                 face_vector  TEXT,
                 created_at   TIMESTAMP DEFAULT (strftime('%s','now'))
               )"""
        )
        conn.execute("INSERT INTO asset_reference_set_new SELECT * FROM asset_reference_set")
        conn.execute("DROP TABLE asset_reference_set")
        conn.execute("ALTER TABLE asset_reference_set_new RENAME TO asset_reference_set")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_refset_asset ON asset_reference_set(asset_id)")
        conn.execute("COMMIT")
        logger.info("已迁移 asset_reference_set：解除 ref_kind 枚举 CHECK（支持链式参考图新类型）")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        try:
            conn.execute("PRAGMA foreign_keys=ON")
        except Exception:
            pass


def init_db():
    conn = get_conn()
    try:
        conn.executescript(_SCHEMA)
        conn.executescript(_SCRIPT_SCHEMA)  # SPEC-DEV-001 script v2 三级结构（幂等）
        _migrate(conn)
        # 项目中心列表高频查询（GET /projects）加速：
        # 复合覆盖索引 (user_id, deleted_at, updated_at) 同时服务
        #   WHERE user_id=? AND deleted_at IS NULL 与 ORDER BY updated_at DESC
        # 避免全表扫描 + 文件排序；CREATE INDEX IF NOT EXISTS 幂等，重启安全。
        for _idx_sql in (
            "CREATE INDEX IF NOT EXISTS idx_projects_user_del_updated "
            "ON projects(user_id, deleted_at, updated_at)",
            "CREATE INDEX IF NOT EXISTS idx_projects_user_deleted "
            "ON projects(user_id, deleted_at)",
            # 项目中心详情 / 管线 / 生产视图加速：
            #   - compute_current_phase 对每个项目发 6 条 segments/generation_tasks COUNT，
            #   - pipeline 的 generation_tasks JOIN segments、list_segments、production 的 N+1 查询
            # 均依赖 segment↔project 的反查。idx_segments_project 让这些 WHERE project_id=? 走索引；
            # idx_generation_tasks_segment(+task_type) 让 generation_tasks 按 segment_id 反查走索引，
            # 消除 production 视图的 N+1 与 pipeline 的 JOIN 全表扫描。幂等，重启安全。
            "CREATE INDEX IF NOT EXISTS idx_segments_project "
            "ON segments(project_id)",
            "CREATE INDEX IF NOT EXISTS idx_generation_tasks_segment "
            "ON generation_tasks(segment_id)",
            "CREATE INDEX IF NOT EXISTS idx_generation_tasks_segment_type "
            "ON generation_tasks(segment_id, task_type)",
        ):
            try:
                conn.execute(_idx_sql)
            except Exception:
                pass
        # 单用户初始化（personal_local_only）
        cur = conn.execute("SELECT 1 FROM users WHERE user_id=?", (SINGLE_USER_ID,))
        if not cur.fetchone():
            conn.execute(
                "INSERT INTO users (user_id, nickname, membership_tier, points_balance) VALUES (?,?,?,?)",
                (SINGLE_USER_ID, "小志", "personal", DEFAULT_POINTS),
            )
        conn.commit()
    finally:
        conn.close()


def uid():
    return str(uuid.uuid4())


def now_ms():
    return int(time.time() * 1000)


def row_to_dict(row):
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


# ----------------------- 手册 M5 全局风格锚点 / M2 unclassified_nodes -----------------------
def save_style_anchor(project_id, reference_image, lighting=None,
                      color_temperature=None, mood=None):
    """持久化全局风格锚点（遗漏 2 修复），并挂接到 projects.style_anchor_id。"""
    anchor_id = uid()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO style_anchors "
            "(anchor_id, project_id, reference_image, lighting, color_temperature, mood) "
            "VALUES (?,?,?,?,?,?)",
            (anchor_id, project_id, reference_image, lighting, color_temperature, mood))
        conn.execute("UPDATE projects SET style_anchor_id=? WHERE project_id=?",
                     (anchor_id, project_id))
        conn.commit()
    finally:
        conn.close()
    return anchor_id


def get_project_style_anchor(project_id):
    """取项目当前生效的全局风格锚点（最近一条）。"""
    conn = get_conn()
    try:
        return row_to_dict(conn.execute(
            "SELECT * FROM style_anchors WHERE project_id=? "
            "ORDER BY created_at DESC LIMIT 1", (project_id,)).fetchone())
    finally:
        conn.close()


def annotate_unclassified_node(node_name, annotation):
    """前端手动标注未知节点后存库（M2 层3 收口）。"""
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE unclassified_nodes SET status='annotated', annotation=? "
            "WHERE node_name=?",
            (annotation, node_name))
        conn.commit()
    finally:
        conn.close()


# ----------------------------- 通用查询助手 -----------------------------
def fetch_one(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return row_to_dict(cur.fetchone())


def fetch_all(conn, sql, params=()):
    cur = conn.execute(sql, params)
    return [row_to_dict(r) for r in cur.fetchall()]


# ----------------------------- 表名常量（单一来源，避免拼写散落） -----------------------------
TABLES = {
    "users": "users",
    "projects": "projects",
    "segments": "segments",
    "shots": "shots",
    "assets": "assets",
    "asset_stages": "asset_stages",
    "asset_poses": "asset_poses",
    "asset_reference_set": "asset_reference_set",
    "identity_card": "identity_card",
    "standard_portrait": "standard_portrait",
    "segment_asset_refs": "segment_asset_refs",
    "generation_tasks": "generation_tasks",
    "generation_logs": "generation_logs",
    "image_tasks": "image_tasks",
    "memoir_tasks": "memoir_tasks",
    "point_transactions": "point_transactions",
    "messages": "messages",
    "operation_logs": "operation_logs",
    "settings": "settings",
    "templates": "templates",
    "memoirs": "memoirs",
    "memoir_chapters": "memoir_chapters",
    "memoir_fact_anchors": "memoir_fact_anchors",
    "feedbacks": "feedbacks",
    "module_versions": "module_versions",
    "module_flags": "module_flags",
    "lora_train_tasks": "lora_train_tasks",
    "lora_models": "lora_models",
    "skills": "skills",
    "memory": "memory",
    "model_declarations": "model_declarations",
    # 创意工坊（灵感卡下游落地 / 词条审核待办 / 采纳偏好 / 生成历史）
    "creative_hooks": "creative_hooks",
    "creative_lexicon_pending": "creative_lexicon_pending",
    "creative_adoptions": "creative_adoptions",
    "creative_gen_history": "creative_gen_history",
}


# ----------------------------- 事务与 CRUD 封装 -----------------------------
# 安全提示：以下 helper 的 table / where / order_by 参数直接拼入 SQL，调用方必须
# 保证这些标识符来自内部常量（TABLES）或硬编码，不得直接拼接用户输入。


@contextmanager
def transaction(conn):
    """自动提交/回滚的事务上下文。

    用法：
        with transaction(conn) as c:
            insert_row(c, ...)
            update_row(c, ...)
    """
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _build_insert(table, data):
    cols = list(data.keys())
    placeholders = ",".join(["?"] * len(cols))
    sql = "INSERT INTO %s (%s) VALUES (%s)" % (table, ",".join(cols), placeholders)
    return sql, tuple(data.values())


def _build_update(table, data, pk):
    data = {k: v for k, v in data.items() if k != pk}
    if not data:
        raise ValueError("update data is empty")
    cols = ["%s=?" % k for k in data.keys()]
    sql = "UPDATE %s SET %s WHERE %s=?" % (table, ",".join(cols), pk)
    return sql, tuple(data.values())


def insert_row(conn, table, data, returning=None):
    """插入一行并返回指定列（SQLite 3.35+ 支持 RETURNING）。

    :param returning: None 或单列名，如 'id'
    :return: returning 指定时返回该列值，否则 None
    """
    sql, params = _build_insert(table, data)
    if returning:
        cur = conn.execute(sql + " RETURNING %s" % returning, params)
        row = cur.fetchone()
        return row[0] if row else None
    conn.execute(sql, params)
    return None


def update_row(conn, table, row_id, data, pk="id"):
    """按主键更新。data 中即使含 pk 也会被忽略。返回影响行数。"""
    sql, params = _build_update(table, data, pk)
    cur = conn.execute(sql, params + (row_id,))
    return cur.rowcount


def delete_row(conn, table, row_id, pk="id"):
    """按主键删除。返回影响行数。"""
    cur = conn.execute("DELETE FROM %s WHERE %s=?" % (table, pk), (row_id,))
    return cur.rowcount


def get_by_id(conn, table, row_id, pk="id"):
    """按主键查询单行。"""
    return fetch_one(conn, "SELECT * FROM %s WHERE %s=?" % (table, pk), (row_id,))


def get_setting(conn, key, default=None):
    """读取通用设置（settings 表）。value 自动 JSON 解析；不存在返回 default。

    用于承载「设置中的模板配置」（如文生图模板库 t2iTemplates），
    让模板配置与 modelSettings 等复用同一 settings 表。
    """
    row = fetch_one(conn, "SELECT value FROM settings WHERE key=?", (key,))
    if not row or not row.get("value"):
        return default
    try:
        return json.loads(row["value"])
    except Exception:
        return default


def set_setting(conn, key, value):
    """写入通用设置（settings 表）。value 自动 JSON 序列化（确保可序列化）。"""
    blob = json.dumps(value, ensure_ascii=False)
    now = int(time.time())
    conn.execute(
        "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, blob, now))
    conn.commit()


def exists(conn, table, where, params=()):
    """条件是否存在记录（where 语句直接拼入 SQL，调用方保证安全）。"""
    sql = "SELECT 1 FROM %s WHERE %s LIMIT 1" % (table, where)
    return conn.execute(sql, params).fetchone() is not None


def count_rows(conn, table, where=None, params=()):
    """计数。"""
    sql = "SELECT COUNT(*) FROM %s" % table
    if where:
        sql += " WHERE %s" % where
    return conn.execute(sql, params).fetchone()[0]


def list_rows(conn, table, where=None, params=(), order_by=None, limit=None, offset=None):
    """列表查询（where / order_by 直接拼入 SQL，调用方保证安全）。"""
    sql = "SELECT * FROM %s" % table
    if where:
        sql += " WHERE %s" % where
    if order_by:
        sql += " ORDER BY %s" % order_by
    if limit is not None:
        sql += " LIMIT %d" % int(limit)
    if offset is not None:
        sql += " OFFSET %d" % int(offset)
    return fetch_all(conn, sql, params)


def upsert_row(conn, table, data, conflict_columns, update_columns=None):
    """SQLite upsert（INSERT ... ON CONFLICT DO UPDATE）。

    :param conflict_columns: 冲突判定列名列表，如 ['user_id', 'key']
    :param update_columns: 需要更新的列名列表；None 表示更新除冲突列外的所有列
    """
    cols = list(data.keys())
    placeholders = ",".join(["?"] * len(cols))
    conflict = ",".join(conflict_columns)
    if update_columns is None:
        update_columns = [c for c in cols if c not in conflict_columns]
    updates = ["%s=excluded.%s" % (c, c) for c in update_columns]
    if not updates:
        raise ValueError("upsert has no columns to update")
    sql = "INSERT INTO %s (%s) VALUES (%s) ON CONFLICT(%s) DO UPDATE SET %s" % (
        table, ",".join(cols), placeholders, conflict, ",".join(updates)
    )
    conn.execute(sql, tuple(data.values()))


# ----------------------------- 业务封装（与现有模块衔接） -----------------------------
def ensure_user(conn):
    """确保单用户存在。"""
    if not exists(conn, TABLES["users"], "user_id=?", (SINGLE_USER_ID,)):
        insert_row(conn, TABLES["users"], {
            "user_id": SINGLE_USER_ID,
            "nickname": "小志",
            "membership_tier": "personal",
            "points_balance": DEFAULT_POINTS,
        })


def get_user_points(conn):
    """获取当前单用户积分余额。"""
    row = get_by_id(conn, TABLES["users"], SINGLE_USER_ID, pk="user_id")
    return row["points_balance"] if row else DEFAULT_POINTS


def set_user_points(conn, balance):
    """设置当前单用户积分余额。"""
    update_row(conn, TABLES["users"], SINGLE_USER_ID,
               {"points_balance": balance, "updated_at": now_ms()}, pk="user_id")


def insert_point_transaction(conn, amount, txn_type, task_id=None, idempotency_key=None):
    """写入积分流水。"""
    if idempotency_key is None:
        idempotency_key = uid()
    insert_row(conn, TABLES["point_transactions"], {
        "txn_id": uid(),
        "user_id": SINGLE_USER_ID,
        "amount": amount,
        "type": txn_type,
        "task_id": task_id,
        "idempotency_key": idempotency_key,
    })


def list_projects_for_user(conn, limit=None, offset=None, order_by="updated_at DESC"):
    """我的项目查询（服务于 MyData.vue / 项目中心）。"""
    return list_rows(
        conn, TABLES["projects"],
        where="user_id=? AND deleted_at IS NULL",
        params=(SINGLE_USER_ID,),
        order_by=order_by, limit=limit, offset=offset,
    )


def list_assets_for_user(conn, asset_type=None, limit=None, offset=None, order_by="updated_at DESC"):
    """我的资产查询（服务于 MyData.vue / 资产库）。"""
    where = "user_id=?"
    params = [SINGLE_USER_ID]
    if asset_type:
        where += " AND type=?"
        params.append(asset_type)
    return list_rows(conn, TABLES["assets"], where=where, params=tuple(params),
                     order_by=order_by, limit=limit, offset=offset)


def list_image_tasks_for_user(conn, status=None, limit=None, offset=None, order_by="created_at DESC"):
    """我的成片查询（服务于 MyData.vue / 文生图历史）。"""
    where = "1=1"
    params = []
    if status:
        where += " AND status=?"
        params.append(status)
    return list_rows(conn, TABLES["image_tasks"], where=where, params=tuple(params),
                     order_by=order_by, limit=limit, offset=offset)


def log_operation(conn, action, object_type=None, object_id=None, object_name=None,
                  diff=None, status="success", cost_credits=0):
    conn.execute(
        """INSERT INTO operation_logs
           (log_id, user_id, action, object_type, object_id, object_name, diff, status, cost_credits)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (uid(), SINGLE_USER_ID, action, object_type, object_id, object_name,
         diff and json.dumps(diff, ensure_ascii=False), status, cost_credits),
    )


def push_message(conn, mtype, title, content, action_url=None):
    conn.execute(
        """INSERT INTO messages (message_id, user_id, type, title, content, action_url)
           VALUES (?,?,?,?,?,?)""",
        (uid(), SINGLE_USER_ID, mtype, title, content, action_url),
    )
    # §5.10.4 / §18：消息实时推送（WebSocket 优先；REDUN-01 前端轮询兜底）
    try:
        from realtime import publish as _ws_publish
        _ws_publish("notifications", "new",
                    {"type": mtype, "title": title, "content": content, "action_url": action_url})
    except Exception:
        pass


if __name__ == "__main__":
    import json
    init_db()
    print("DB initialized at", DB_PATH)
