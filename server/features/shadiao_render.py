# -*- coding: utf-8 -*-
"""沙雕动画 · V1.0 渲染合成器（《沙雕动画模块-后端设计文档》§6 渲染管线 / §9 V1.0）

纯本地 ffmpeg 拼贴合成，零模型调用：
  分镜行(scene 背景 + 角色/表情/特效叠加 + 花字字幕 + 转场 + 音效/BGM) -> mp4。

设计对照（2026 最新实践，禁闭门造车）：
  - xfade 链式 offset 逐段累加并减已重叠转场（腾讯云 2026-08 自动化视频管道 / ffmpeg-micro 2026-05）
  - 转场时长必须被相邻镜头时长夹紧（腾讯云 2026-08 实测坑：xfade 转场大于任一段时长直接报错）
  - 图片->视频流用 -loop 1 -t（ffmpeg-micro slideshow 模式）
  - 中文字幕用 libass（ASS）+ fontsdir，规避 drawtext 转义地狱
  - SVG 素材经 cairosvg 光栅化（ffmpeg 无 svg 解码器，实测确认）
"""
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import hashlib
import math

from db import get_conn, fetch_one, fetch_all
from features import shadiao_lib as lib
from features import shadiao_rig_v2 as rig_v2

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

RENDER_OUT = os.path.join(lib.OUTPUTS, "shadiao", "render")
CACHE_DIR = os.path.join(lib.OUTPUTS, "shadiao", "render_cache")
os.makedirs(RENDER_OUT, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)

FPS = 30
TRANS_DEFAULT = 0.4
_DEFAULT_TRANSITION = "fade"

# 转场关键词 -> xfade transition（从分镜 effect 提取；无命中 -> fade）
_TRANSITION_MAP = {
    "淡出": "fade", "淡入": "fade", "闪白": "fadeblack", "闪黑": "fadeblack",
    "左推": "slideleft", "右推": "slideright", "上推": "slideup", "下推": "slidedown",
    "圆圈": "circleopen", "百叶": "wipeleft", "溶解": "fade",
}
_COMPOSITIONS = [
    {"id": "default", "name": "拼贴动画 · 默认", "desc": "场景铺底 + 角色/表情/特效叠加 + 花字字幕 + 转场 + 音效/BGM"},
    {"id": "no-fx", "name": "纯净版 · 无特效叠加", "desc": "仅场景+角色+字幕，不叠加特效图（素材不足时兜底）"},
]
_BG_COLORS = ["#2b3a67", "#4a2f5a", "#1f4d4a", "#6b3a3a", "#2f4f6b", "#5a4a2f"]


# ---------------- 素材定位 / 光栅化 ----------------
def _asset_abs_path(a):
    f = (a.get("file") or "")
    if not f:
        return None
    if f.startswith("/file?name="):
        rel = f.split("name=", 1)[1]
        return os.path.join(lib.OUTPUTS, rel)
    # manifest file 相对 shadiao-assets/；兼容历史带 "shadiao-assets/" 前缀的数据
    base = os.path.join(lib.ROOT, "frontend", "public", "shadiao-assets")
    p = os.path.join(base, f)
    if not os.path.isfile(p) and f.startswith("shadiao-assets/"):
        p = os.path.join(base, f[len("shadiao-assets/"):])
    return p if os.path.isfile(p) else None


def _rasterize(path):
    """svg -> png（Playwright/Chromium 渲染，透明背景，缓存 by sha1）；png/webp 原样；音频/其它返回 (None,0,0)。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".svg":
        try:
            with open(path, "rb") as f:
                data = f.read()
            key = hashlib.sha1(data).hexdigest()[:16]
            out = os.path.join(CACHE_DIR, key + ".png")
            if not os.path.isfile(out):
                script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "svg2png.cjs")
                r = subprocess.run(["node", script, path, out, "2"],
                                   capture_output=True, text=True, timeout=120)
                if r.returncode != 0:
                    raise RuntimeError((r.stderr or r.stdout or "")[:300])
                # 1x 光栅 -> PIL 放大 2x（内容完整 + 高清），覆盖缓存
                try:
                    from PIL import Image
                    _im = Image.open(out)
                    _w, _h = _im.size
                    if max(_w, _h) < 700:
                        _im = _im.resize((_w * 2, _h * 2), Image.LANCZOS)
                        _im.save(out)
                except Exception:
                    pass
            return out, *_probe_size(out)
        except Exception:
            return None, 0, 0
    if ext in (".png", ".webp", ".jpg", ".jpeg", ".gif"):
        return path, *_probe_size(path)
    return None, 0, 0


def _probe_size(path):
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", path],
                           capture_output=True, text=True, timeout=30)
        parts = r.stdout.strip().split("x")
        if len(parts) == 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 0, 0


def _resolve_assets(manifest, user_assets):
    idx = {}
    for a in (manifest.get("assets") or []):
        idx[a["name"]] = a
    for a in user_assets:
        idx[a["name"]] = a
    return idx


def _find_by_name(idx, text):
    t = str(text or "").strip().lstrip("@").strip()
    if not t:
        return None
    if t in idx:
        return idx[t]
    for n, a in idx.items():
        if t in n or n in t:
            return a
    return None


def _make_solid_png(path, w, h, color):
    from PIL import Image
    Image.new("RGB", (w, h), color).save(path, "PNG")


# ---------------- 单镜构建 ----------------
def _resolve_scene(shot, idx):
    """场景素材解析：优先 shot.scene；为空时从 desc 文本匹配场景素材关键词（前端分镜表无场景列，场景写在画面描述里）。"""
    t = str(shot.get("scene") or "").strip().lstrip("@").strip()
    if t:
        a = _find_by_name(idx, t)
        if a:
            return a
    desc = str(shot.get("desc") or "")
    for a in idx.values():
        if a.get("category") != "scene":
            continue
        name = str(a.get("name") or "")
        for kw in re.split(r"[·\s（(]", name):
            kw = kw.strip()
            if len(kw) >= 2 and kw in desc:
                return a
    return None


def _anim_params(shot, shot_idx, ci, ei, has_fx):
    """V1.2 事件帧引擎（逐帧研究朱大镖/虾仁技法后重构）：
    - 镜头：默认静止（真片 99% 镜头静止）；事件时刻(t>=0.3)冲击推近+回弹+震感衰减；近景/特写=±2px 手持微抖（静止为主）
    - 角色：默认站桩（不做连续摆动）；拍桌类=下压回弹；走动类=瞬移跳变（0.4s 跳变，无连续补间）
    - 表情：弹脸式（0.12s 弹入 1.1 倍 → 停留 0.4s → 0.15s 弹出消失）
    - 特效：一次爆发（0.25s 冲到 1.6 倍 → 0.35s 缩到 0 消失，无循环）
    """
    desc = str(shot.get("desc") or "")
    shot_type = str(shot.get("shot") or "")
    dur = float(shot.get("dur") or 4)
    if dur <= 0:
        dur = 4.0
    event = has_fx or any(k in desc for k in ("拍桌", "砸", "撞", "摔", "怒视", "炸", "爆", "轰", "电", "雷", "击", "烧", "焦", "闪"))
    # §8.6 景别→初始缩放（Ken Burns：远景/全景 100%、中景 120%、近景/特写 150%；推近 100→140，拉远反向）
    base_s = 1.0
    if "特写" in shot_type or "近景" in shot_type:
        base_s = 1.5
    elif "中景" in shot_type:
        base_s = 1.2
    pan = 0.0
    if "拉远" in desc or "后退" in desc:
        kb_s = "if(gte(t,0.3),%(b)f*max(1.0,1.0-0.20*(t-0.3)/max(0.01,%(d)f)),%(b)f)" % {"b": base_s, "d": dur}
    else:
        # 默认渐进推近（Ken Burns）：构图中心缩放，100→140%（对标 Remotion interpolate(frame,[0,100],[1,1.15]) / ffmpeg zoompan d=120）
        kb_s = "if(gte(t,0.3),%(b)f*(1.0+0.40*(t-0.3)/max(0.01,%(d)f)),%(b)f)" % {"b": base_s, "d": dur}
    # 镜头：默认静止；事件时刻冲击推近+回弹+震感衰减；近景/特写=±6px 手持微抖（§8.5 颤抖硬规范）
    if event:
        bg_s = "if(gte(t,0.3),1.0+0.22*exp(-8*(t-0.3)),1.0)"
        bg_x = "if(gte(t,0.3),6*sin(30*(t-0.3))*exp(-8*(t-0.3)),0)"
        bg_y = "if(gte(t,0.3),6*cos(26*(t-0.3))*exp(-8*(t-0.3)),0)"
    elif "特写" in shot_type or "近景" in shot_type:
        bg_s, bg_x, bg_y = "1.0", "6*sin(30*t)", "6*cos(27*t)"
    else:
        bg_s, bg_x, bg_y = "1.0", "0", "0"
    # §8.6 镜头应用：初始缩放（景别）+ Ken Burns 渐进（叠加事件冲击，取缩放动画为 max 组合）
    if base_s != 1.0 or True:
        bg_s = kb_s
    # 角色：默认站桩；走路=连续位移（0→55% 时长从左到右）+ 身体弹跳（腿摆由 rig walk 动作提供）
    if any(k in desc for k in ("拍桌", "站起来", "怒视", "砸", "摔")):
        role_x = "(W-w)/2"
        role_y = "H-h-120+85*exp(-5*mod(t,1.1))"
    elif any(k in desc for k in ("走", "跑", "逃", "追", "溜", "冲")):
        role_x = "(W-w)/2-260+520*min(1,max(0,t/%(d2)f))" % {"d2": max(0.01, dur * 0.55)}
        role_y = "H-h-120-10*abs(sin(7*t))"
    else:
        role_x, role_y = "(W-w)/2", "H-h-120"
    # 表情：弹脸式（弹入→停留→弹出）
    ex_s = "if(lte(t,0.12),0.2+0.9*(t/0.12),if(lte(t,0.52),1.1,max(0.05,1.1*max(0,1-(t-0.52)/0.15))))"
    ex_x = "(W-w)/2"
    ex_y = "H*0.16"
    # 特效：一次爆发（0.25s 冲 1.6 → 0.35s 缩 0）；G1 锚定角色肢体（右拳 ≈ 角色 x+0.22W、y+0.19H）
    fx_s = "if(lte(t,0.25),0.3+1.3*(t/0.25),if(lte(t,0.6),1.6*max(0,1-(t-0.25)/0.35),0.05))"
    fx_x = "((%(rx)s))+0.22*W" % {"rx": role_x}
    fx_y = "((%(ry)s))+0.19*H" % {"ry": role_y}
    # 拟声字：弹入→停留→弹出（随特效出现，贴在特效上方）
    om_s = "if(lte(t,0.1),0.2+0.9*(t/0.1),if(lte(t,0.6),1.1,max(0.05,1.1*max(0,1-(t-0.6)/0.2))))"
    om_x = "((%(fx)s))" % {"fx": fx_x}
    om_y = "((%(fy)s))-0.14*H" % {"fy": fx_y}
    return dict(bg_s=bg_s, bg_x=bg_x, bg_y=bg_y, role_x=role_x, role_y=role_y,
                ex_x=ex_x, ex_y=ex_y, ex_s=ex_s, fx_s=fx_s, fx_x=fx_x, fx_y=fx_y,
                om_s=om_s, om_x=om_x, om_y=om_y)


# §8.8 动作关键帧表（与拼装器 ACTIONS 对齐：rotation 度数 / loop 秒）
_RIG_ACTIONS = {
    "idle": {"loop": 0, "tracks": {}},
    "wave": {"loop": 1.4, "tracks": {"arm_r": [(0, 0), (0.35, 60), (0.7, -40), (1.05, 50), (1.4, 0)]}},
    "walk": {"loop": 1.2, "tracks": {"leg_l": [(0, 40), (0.3, -40), (0.6, 40), (0.9, -40), (1.2, 40)],
                                      "leg_r": [(0, -40), (0.3, 40), (0.6, -40), (0.9, 40), (1.2, -40)],
                                      "arm_l": [(0, -25), (0.3, 25), (0.6, -25), (0.9, 25), (1.2, -25)],
                                      "arm_r": [(0, 25), (0.3, -25), (0.6, 25), (0.9, -25), (1.2, 25)],
                                      "body": [(0, 0), (0.3, 5), (0.6, 0), (0.9, -5), (1.2, 0)]}},
    "nod": {"loop": 1.0, "tracks": {"head": [(0, 0), (0.25, 22), (0.5, -10), (0.75, 18), (1.0, 0)]}},
    "punch": {"loop": 0.8, "tracks": {"arm_r": [(0, -60), (0.2, 120), (0.4, 20), (0.6, 100), (0.8, -10)],
                                      "arm_l": [(0, 0), (0.2, -35), (0.4, 0), (0.6, -30), (0.8, 5)],
                                      "body": [(0, 0), (0.2, 8), (0.5, -2), (0.8, 0)]}},
    "hit": {"loop": 1.2, "tracks": {"head": [(0, 0), (0.2, -35), (0.5, 25), (0.8, -15), (1.2, -30)],
                                    "body": [(0, 0), (0.2, -8), (0.5, 6), (0.8, -4), (1.2, -6)]}},
}
# 13 骨动作模板（与前端 partLibrary.js BONE_ACTIONS tracks 逐字一致；dict 格式 t/rotation/dy）
_BONE_ACTIONS = {
    "站桩": {"loop": 0, "tracks": {"body": [{"t": 0, "rotation": 0, "dy": 0}]}},
    "挥手": {"loop": 1.6, "tracks": {
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -55}, {"t": 0.6, "rotation": -35}, {"t": 0.9, "rotation": -60}, {"t": 1.2, "rotation": -30}, {"t": 1.6, "rotation": 0}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 70}, {"t": 0.6, "rotation": 50}, {"t": 0.9, "rotation": 75}, {"t": 1.2, "rotation": 55}, {"t": 1.6, "rotation": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 6}, {"t": 0.6, "rotation": -4}, {"t": 0.9, "rotation": 6}, {"t": 1.6, "rotation": 0}],
    }},
    "走路": {"loop": 1.2, "tracks": {
        "leg_l_upper": [{"t": 0, "rotation": 25}, {"t": 0.3, "rotation": -25}, {"t": 0.6, "rotation": 25}, {"t": 0.9, "rotation": -25}, {"t": 1.2, "rotation": 25}],
        "leg_l_lower": [{"t": 0, "rotation": 40}, {"t": 0.3, "rotation": 10}, {"t": 0.6, "rotation": 40}, {"t": 0.9, "rotation": 10}, {"t": 1.2, "rotation": 40}],
        "leg_l_foot": [{"t": 0, "rotation": -10}, {"t": 0.3, "rotation": 15}, {"t": 0.6, "rotation": -10}, {"t": 0.9, "rotation": 15}, {"t": 1.2, "rotation": -10}],
        "leg_r_upper": [{"t": 0, "rotation": -25}, {"t": 0.3, "rotation": 25}, {"t": 0.6, "rotation": -25}, {"t": 0.9, "rotation": 25}, {"t": 1.2, "rotation": -25}],
        "leg_r_lower": [{"t": 0, "rotation": 10}, {"t": 0.3, "rotation": 40}, {"t": 0.6, "rotation": 10}, {"t": 0.9, "rotation": 40}, {"t": 1.2, "rotation": 10}],
        "leg_r_foot": [{"t": 0, "rotation": 15}, {"t": 0.3, "rotation": -10}, {"t": 0.6, "rotation": 15}, {"t": 0.9, "rotation": -10}, {"t": 1.2, "rotation": 15}],
        "arm_l_upper": [{"t": 0, "rotation": 20}, {"t": 0.3, "rotation": -20}, {"t": 0.6, "rotation": 20}, {"t": 0.9, "rotation": -20}, {"t": 1.2, "rotation": 20}],
        "arm_l_lower": [{"t": 0, "rotation": -15}, {"t": 0.3, "rotation": 10}, {"t": 0.6, "rotation": -15}, {"t": 0.9, "rotation": 10}, {"t": 1.2, "rotation": -15}],
        "arm_r_upper": [{"t": 0, "rotation": -20}, {"t": 0.3, "rotation": 20}, {"t": 0.6, "rotation": -20}, {"t": 0.9, "rotation": 20}, {"t": 1.2, "rotation": -20}],
        "arm_r_lower": [{"t": 0, "rotation": 10}, {"t": 0.3, "rotation": -15}, {"t": 0.6, "rotation": 10}, {"t": 0.9, "rotation": -15}, {"t": 1.2, "rotation": 10}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.15, "rotation": 2, "dy": -6}, {"t": 0.3, "rotation": -2, "dy": 0}, {"t": 0.45, "rotation": 2, "dy": -6}, {"t": 0.6, "rotation": 0, "dy": 0}, {"t": 0.75, "rotation": 2, "dy": -6}, {"t": 0.9, "rotation": -2, "dy": 0}, {"t": 1.05, "rotation": 2, "dy": -6}, {"t": 1.2, "rotation": 0, "dy": 0}],
    }},
    "打斗": {"loop": 0, "tracks": {
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": -80}, {"t": 0.35, "rotation": -60}, {"t": 0.55, "rotation": -85}, {"t": 0.8, "rotation": 0}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": 10}, {"t": 0.35, "rotation": 40}, {"t": 0.55, "rotation": 5}, {"t": 0.8, "rotation": 0}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": 30}, {"t": 0.5, "rotation": 45}, {"t": 0.8, "rotation": 0}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": 60}, {"t": 0.5, "rotation": 80}, {"t": 0.8, "rotation": 0}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.15, "rotation": 4, "dy": -4}, {"t": 0.35, "rotation": -2, "dy": 0}, {"t": 0.55, "rotation": 4, "dy": -4}, {"t": 0.8, "rotation": 0, "dy": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": 6}, {"t": 0.35, "rotation": -2}, {"t": 0.55, "rotation": 6}, {"t": 0.8, "rotation": 0}],
    }},
    "受击": {"loop": 0, "tracks": {
        "head": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": -25}, {"t": 0.5, "rotation": 15}, {"t": 0.8, "rotation": -12}, {"t": 1.2, "rotation": -20}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.2, "rotation": 8, "dy": 8}, {"t": 0.5, "rotation": -4, "dy": 4}, {"t": 0.8, "rotation": 6, "dy": 8}, {"t": 1.2, "rotation": 4, "dy": 6}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 60}, {"t": 1.2, "rotation": 45}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 50}, {"t": 1.2, "rotation": 40}],
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -60}, {"t": 1.2, "rotation": -45}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -50}, {"t": 1.2, "rotation": -40}],
    }},
}
# 部件 z 序（对标拼装器舞台叠层：body ← leg → pants/shoes → arms → coat → head → hair → accessory）
_RIG_PART_ORDER = ["body", "leg_l", "leg_r", "pants", "shoes", "arm_l", "arm_r", "coat", "head", "hair", "accessory"]


def _kf_rotation_expr(kfs, loop_dur, var="t"):
    """关键帧 → ffmpeg 度数表达式（分段线性插值；loop 动作包 mod()）。"""
    if not kfs or len(kfs) < 2:
        return "0"
    kfs = sorted(kfs, key=lambda x: x[0])
    v = var if not loop_dur else "mod(%s,%s)" % (var, loop_dur)
    # 反向构建嵌套 if：最后一段为兜底值
    expr = "%.1f" % kfs[-1][1]
    for i in range(len(kfs) - 2, -1, -1):
        t0, r0 = kfs[i]
        t1, r1 = kfs[i + 1]
        seg = "(%.3f)" % t1 if i == len(kfs) - 2 else "((t-%.3f)/%.3f)" % (t0, max(0.001, t1 - t0))
        expr = "if(lte(%s,%.3f), %.1f+(%.1f-%.1f)*%s, %s)" % (v, t1, r0, r1, r0, seg, expr)
    return expr


_SCENE_LAYERS_CACHE = {}
def _scene_layers_manifest():
    global _SCENE_LAYERS_CACHE
    if _SCENE_LAYERS_CACHE:
        return _SCENE_LAYERS_CACHE
    try:
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "..", "frontend", "public", "shadiao-assets", "scene", "layers", "_scene_layers_manifest.json")
        with io.open(p, encoding="utf-8") as f:
            _SCENE_LAYERS_CACHE = json.load(f)
    except Exception:
        _SCENE_LAYERS_CACHE = {"scenes": {}}
    return _SCENE_LAYERS_CACHE

def _match_scene_layers(scene_name):
    # 中文场景名匹配分层场景 key（关键词）
    m = _scene_layers_manifest().get("scenes", {})
    nm = str(scene_name or "")
    for key in m:
        if key in nm or nm in key:
            return m[key]
    if "教室" in nm:
        return m.get("scene_indoor_class")
    if ("城市" in nm and "夜" in nm):
        return m.get("scene_city_night")
    if "废墟" in nm:
        return m.get("scene_ruin_city")
    return None

def _render_scene_layers(sc_key, shot_idx, out_w, out_h, dur, cur):
    # 分层动效：每层透明全画布图 overlay(0,0) + dx/dy/rotation 循环表达式
    inputs = []
    segs = []
    layers = (sc_key or {}).get("layers") or []
    for li, l in enumerate(layers):
        fn = l.get("file") or ""
        if not fn:
            continue
        ap = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "..", "frontend", "public", "shadiao-assets", "scene", "layers", fn)
        pp, pw, ph = _rasterize(ap)
        if not pp or pw <= 0:
            continue
        lab = "s%d_ly%d" % (shot_idx, li)
        inputs.append((pp, "[" + lab + ":v]"))
        kfs = l.get("keyframes") or []
        dx_e = "0"
        dy_e = "0"
        rot_e = None
        if len(kfs) >= 3:
            T = kfs[-1]["t"]
            if T > 0:
                for kf in kfs:
                    prop = kf.get("prop")
                    v = kf.get("value", 0)
                    if prop == "dx":
                        dx_e = "(%s)*(1-abs(mod(t,%s)/%s-1))" % (v, T, kfs[1]["t"])
                    elif prop == "dy":
                        dy_e = "(%s)*(1-abs(mod(t,%s)/%s-1))" % (v, T, kfs[1]["t"])
                    elif prop == "rotation" and rot_e is None:
                        rot_e = "(%s)*sin(2*PI*t/%s)" % (v, T)
        scale = "scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:0:0,format=rgba" % (out_w, out_h, out_w, out_h)
        if rot_e:
            segs.append("[%(lab)s:v]%(scale)s,rotate='(%(rot)s)*PI/180':ow=iw:oh=ih:fillcolor=black@0,format=rgba[%(lab)s_s];"
                        "[%(cur)s][%(lab)s_s]overlay=x='%(dx)s':y='%(dy)s':eval=frame[%(lab)s]"
                        % {"lab": lab, "scale": scale, "rot": rot_e, "cur": cur, "dx": dx_e, "dy": dy_e})
        else:
            segs.append("[%(lab)s:v]%(scale)s[%(lab)s_s];"
                        "[%(cur)s][%(lab)s_s]overlay=x='%(dx)s':y='%(dy)s':eval=frame[%(lab)s]"
                        % {"lab": lab, "scale": scale, "cur": cur, "dx": dx_e, "dy": dy_e})
        cur = lab
    return inputs, segs, cur

# --- 13 骨骨骼渲染（PIL 逐帧 → 透明 webm；与前端 partLibrary.js 同构：socket 父子链 + 全局缩放）---
_BONE_DIR = os.path.join(lib.ROOT, "frontend", "public", "shadiao-assets", "role", "parts_qb", "girl_pink_bone_ready")
_BONE_META_JSON = os.path.join(_BONE_DIR, "bones_meta.json")
_BONE_TREE = [
    {"id": "body", "parent": None},
    {"id": "head", "parent": "body"},
    {"id": "arm_l_upper", "parent": "body"}, {"id": "arm_l_lower", "parent": "arm_l_upper"}, {"id": "arm_l_hand", "parent": "arm_l_lower"},
    {"id": "arm_r_upper", "parent": "body"}, {"id": "arm_r_lower", "parent": "arm_r_upper"}, {"id": "arm_r_hand", "parent": "arm_r_lower"},
    {"id": "leg_l_upper", "parent": "body"}, {"id": "leg_l_lower", "parent": "leg_l_upper"}, {"id": "leg_l_foot", "parent": "leg_l_lower"},
    {"id": "leg_r_upper", "parent": "body"}, {"id": "leg_r_lower", "parent": "leg_r_upper"}, {"id": "leg_r_foot", "parent": "leg_r_lower"},
]

def _bone_meta():
    try:
        with open(_BONE_META_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def _bone_eval_st(tracks, t, loop_dur):
    """t 秒 → {bone: {rotation, dy}}（线性插值；loop 循环取模）"""
    st = {}
    for p, kfs in (tracks or {}).items():
        if not kfs:
            continue
        tt = t
        if loop_dur and loop_dur > 0 and t > loop_dur:
            tt = t % loop_dur
        if tt <= kfs[0]["t"]:
            st[p] = {"rotation": kfs[0].get("rotation", 0), "dy": kfs[0].get("dy", 0)}
            continue
        if tt >= kfs[-1]["t"]:
            st[p] = {"rotation": kfs[-1].get("rotation", 0), "dy": kfs[-1].get("dy", 0)}
            continue
        for i in range(len(kfs) - 1):
            a, b = kfs[i], kfs[i + 1]
            if a["t"] <= tt <= b["t"]:
                span = (b["t"] - a["t"]) or 1e-6
                f = (tt - a["t"]) / span
                st[p] = {
                    "rotation": a.get("rotation", 0) + (b.get("rotation", 0) - a.get("rotation", 0)) * f,
                    "dy": a.get("dy", 0) + (b.get("dy", 0) - a.get("dy", 0)) * f,
                }
                break
    return st

def _bone_draw(canvas, bid, px, py, world_deg, st, meta, imgs, socks):
    from PIL import Image
    m = meta["bones"].get(bid)
    img = imgs.get(bid)
    if not m or img is None:
        return
    rot = (st.get(bid) or {}).get("rotation") or 0
    dy = (st.get(bid) or {}).get("dy") or 0
    ang = world_deg + rot
    gs = meta.get("gs") or 0.45
    w = img.width * m["scale"] * gs
    h = img.height * m["scale"] * gs
    if w < 2 or h < 2:
        return
    layer = img.resize((int(round(w)), int(round(h))), Image.LANCZOS)
    pv = m["pivot"]
    cx = int(round(pv["x"] * w))
    cy = int(round(pv["y"] * h))
    iw, ih = int(w), int(h)
    tmp = Image.new("RGBA", (iw * 2, ih * 2), (0, 0, 0, 0))
    tmp.alpha_composite(layer, (iw // 2, ih // 2))
    # 前端 canvas rotate 正角=顺时针；PIL rotate 正角=逆时针（图像坐标 y 向下），故取 -ang
    tmp = tmp.rotate(-ang, resample=Image.BICUBIC, center=(iw // 2 + cx, ih // 2 + cy))
    canvas.alpha_composite(tmp, (int(round(px - cx)) - iw // 2, int(round(py + dy - cy)) - ih // 2))
    for child in _BONE_TREE:
        if child["parent"] != bid:
            continue
        cid = child["id"]
        sk = (socks.get(bid) or {}).get(cid) or m.get("tip") or {"x": 0.5, "y": 1.0}
        ox = (sk["x"] - pv["x"]) * w
        oy = (sk["y"] - pv["y"]) * h
        rad = math.radians(ang)
        nx = ox * math.cos(rad) - oy * math.sin(rad)
        ny = ox * math.sin(rad) + oy * math.cos(rad)
        _bone_draw(canvas, cid, px + nx, py + dy + ny, ang, st, meta, imgs, socks)

def _render_bone_frames(rig, dur, out_w, out_h):
    """逐帧 PIL 渲染 13 骨角色 → 透明 webm。返回 webm 路径；失败返回 None。"""
    import tempfile
    from PIL import Image
    meta = _bone_meta()
    if not meta:
        return None
    imgs = {}
    for bid, m in meta["bones"].items():
        p = os.path.join(_BONE_DIR, m["file"])
        if os.path.isfile(p):
            try:
                imgs[bid] = Image.open(p).convert("RGBA")
            except Exception:
                pass
    if "body" not in imgs:
        return None
    act_name = rig.get("action") or "站桩"
    act = _BONE_ACTIONS.get(act_name, _BONE_ACTIONS.get("站桩", {}))
    tracks = rig.get("tracks") or (act.get("tracks") or {})
    loop_dur = rig.get("loop_dur") or (act.get("loop") or 0)
    stage_w, stage_h = 512, 640
    scale = min(out_w / stage_w, out_h / stage_h)
    disp_w, disp_h = int(stage_w * scale), int(stage_h * scale)
    tmpdir = tempfile.mkdtemp(prefix="bone_", dir=RENDER_OUT)
    nframes = max(1, int(round(dur * FPS)))
    try:
        for fi in range(nframes):
            t = fi / FPS
            st = _bone_eval_st(tracks, t, loop_dur)
            cv = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
            root = meta.get("root") or {"x": 256, "y": 292}
            _bone_draw(cv, "body", root["x"], root["y"], 0, st, meta, imgs, meta.get("sockets") or {})
            cv = cv.resize((disp_w, disp_h), Image.LANCZOS)
            out_cv = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            out_cv.alpha_composite(cv, ((out_w - disp_w) // 2, (out_h - disp_h) // 2))
            out_cv.save(os.path.join(tmpdir, "f_%05d.png" % fi))
        webm = os.path.join(tmpdir, "bone.webm")
        r = subprocess.run([FFMPEG, "-y", "-framerate", str(FPS), "-i", os.path.join(tmpdir, "f_%05d.png"),
                            "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "20", webm],
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0 or not os.path.isfile(webm):
            return None
        return webm
    except Exception:
        return None

# --- 位图 Q 版部位骨架锚点（512×512 画布、锚点居中，绕中心旋转=绕锚点）---

_QB_ANCHORS = {
    "head": (256, 285), "hair": (256, 270), "accessory": (256, 270),
    "body": (256, 380),
    "arm_l": (176, 300), "arm_r": (336, 300),
    "leg_l": (221, 470), "leg_r": (291, 470),
}

def _render_rig(rig, shot, shot_idx, out_w, out_h, no_fx, role_x, role_y, role_h, dur, cur_in=None):
    """§8.8 按 rig 部件合成角色：每部件透明 PNG 独立输入，rotate(关键帧) + overlay(锚点换算)。
    返回 (inputs, chain_seg) —— chain_seg 为滤镜串列表，[0] 前缀由调用方补主输入。"""
    if rig.get("bone_v2"):
        # 骨骼引擎 V2（Spine 数学 + 17 动作模组 + 表情）：逐帧 PNG 序列（跳过中间 webm 编码，
        # 规避服务内反复 subprocess ffmpeg 卡死），整层作为角色输入
        frames_dir = rig_v2.render_bone_v2_frames_dir(rig, dur, out_w, out_h, fps=FPS)
        if frames_dir:
            lab = "s%d_bone" % shot_idx
            _cur0 = cur_in if cur_in else "s%d_base" % shot_idx
            seq = os.path.join(frames_dir, "f_%05d.png")
            _inputs = [(seq, "[" + lab + ":v]")]
            _segs = ["[%(lab)s:v]format=rgba[%(lab)s_s];[%(cur)s][%(lab)s_s]overlay=0:0:shortest=0[%(lab)s]"
                     % {"lab": lab, "cur": _cur0}]
            return _inputs, _segs, lab
    if rig.get("bone"):
        # 13 骨骨骼角色：PIL 逐帧合成透明 webm，整层作为角色输入
        webm = _render_bone_frames(rig, dur, out_w, out_h)
        if webm:
            lab = "s%d_bone" % shot_idx
            _cur0 = cur_in if cur_in else "s%d_base" % shot_idx
            _inputs = [(webm, "[" + lab + ":v]")]
            _segs = ["[%(lab)s:v]format=rgba[%(lab)s_s];[%(cur)s][%(lab)s_s]overlay=0:0:shortest=0[%(lab)s]"
                     % {"lab": lab, "cur": _cur0}]
            return _inputs, _segs, lab
    parts = rig.get("parts") or {}
    wd = rig.get("wardrobe") or {}
    anchors = rig.get("anchor") or {}
    action_name = rig.get("action") or "idle"
    act = _RIG_ACTIONS.get(action_name, _RIG_ACTIONS["idle"])
    tracks = act.get("tracks") or {}
    loop_dur = act.get("loop") or 0
    k = role_h / 640.0  # 舞台 512×640 → 画面高度缩放
    # 关键修复：overlay 表达式里的 h 是“当前部件图高度”（head 等方形件高度远小于舞台），
    # 若 role_y 用 H-h-120，每个部件会按自身图高贴地 → 头/身分离。
    # 这里把 role_y 中的 H-h 替换为固定舞台高（H-640k），角色整体统一贴地定位，部件再叠加内部偏移。
    _stage_h = int(640 * k)
    role_y = role_y.replace("H-h", "H-%.0f" % _stage_h) if "H-h" in role_y else role_y
    # 同理：overlay 表达式里的 w 是“当前部件图宽度”（head 方形件宽度远小于舞台 512k），
    # role_x 用 (W-w)/2 会让每个部件水平基准不同 → 头身 x 错位。统一为固定舞台宽。
    _stage_w = int(512 * k)
    role_x = role_x.replace("(W-w)/2", "(W-%.0f)/2" % _stage_w) if "(W-w)/2" in role_x else role_x

    inputs = []
    segs = []
    cur = cur_in
    idx = 0
    # z 序逐部件：parts[part]（null=隐藏）；wardrobe 槽（coat/hair/pants/shoes/acc）覆盖或追加层
    for part in _RIG_PART_ORDER:
        src = parts.get(part) or wd.get(part)
        if not src:
            continue
        ap = _asset_abs_path({"file": src})
        if not ap or not os.path.isfile(ap):
            continue
        pp, pw, ph = _rasterize(ap)
        if not pp or pw <= 0:
            continue
        lab = "s%d_rg%d" % (shot_idx, idx)
        inputs.append((pp, "[" + lab + ":v]"))
        # 部件 SVG = 全舞台 viewBox(512×640)，内容在 SVG 内部定位：
        # 统一 scale 到舞台映射尺寸，全部叠在同一舞台位置（role_x/role_y），锚点仅作旋转语义
        # 位图 Q 版部位（qb_ 前缀，512×512 锚点居中）：整体画布缩放，按骨架锚点定位
        qb = ("qb_" in os.path.basename(ap)) or ("parts_qb" in ap.replace("\\", "/"))
        if qb:
            w_px = max(1, int(512 * k))
            h_px = w_px
            bx, by = _QB_ANCHORS.get(part, (256, 380))
            ox = "(%s)+%.1f" % (role_x, k * (bx - 256))
            oy = "(%s)+%.1f" % (role_y, k * (by - 256))
        elif part in ("head", "hair", "accessory"):
            h_px = max(1, int(225 * k))
            w_px = max(1, int(round(h_px * pw / ph)))
            ox = "(%s)+%.1f" % (role_x, 256 * k - w_px / 2.0)
            # head 中心对齐躯干顶（viewBox 280，躯干 285-475），盖住躯干上部避免头身悬空；
            # hair/accessory 保持头顶基准（viewBox 190）
            _y_base = 280 * k if part == "head" else 190 * k
            oy = "(%s)+%.1f" % (role_y, _y_base - h_px / 2.0)
        else:
            w_px = max(1, int(512 * k))
            h_px = max(1, int(640 * k))
            ox = role_x
            oy = role_y
        # 旋转动画（关键帧 → 度数表达式 → rotate 绕中心，近似锚点旋转，沙雕风可接受）
        kfs = tracks.get(part) or []
        deg_expr = _kf_rotation_expr(kfs, loop_dur)
        if deg_expr == "0":
            chain_seg = ("[%(lab)s:v]scale=%(w)d:%(h)d,format=rgba[%(lab)s_s];"
                         "[%(cur)s][%(lab)s_s]overlay=x='%(ox)s':y='%(oy)s':eval=frame[%(lab)s]"
                         % {"lab": lab, "cur": cur, "w": w_px, "h": h_px, "ox": ox, "oy": oy})
        else:
            chain_seg = ("[%(lab)s:v]scale=%(w)d:%(h)d,format=rgba,"
                         "rotate='(%(deg)s)*PI/180':ow=iw:oh=ih:fillcolor=black@0[%(lab)s_r];"
                         "[%(cur)s][%(lab)s_r]overlay=x='%(ox)s':y='%(oy)s':eval=frame[%(lab)s]"
                         % {"lab": lab, "cur": cur, "w": w_px, "h": h_px,
                            "deg": deg_expr, "ox": ox, "oy": oy})
        segs.append(chain_seg)
        cur = lab
        idx += 1
    # §8.3 口型三态（对标 Cartoon Studio 三态 + 140ms viseme 交替）：
    # 台词段 [0.3, dur-0.2] 内按 (t*7.14)%2 在 半开/全开 间切换，闭嘴=head 素材自带嘴形
    _line = shot.get("lines") or shot.get("line") or ""
    _head_src = parts.get("head") or wd.get("head") or ""
    _qb_role = ("qb_" in _head_src) or ("parts_qb" in _head_src.replace("\\", "/"))
    if _line and (not no_fx) and (not _qb_role):
        _mdir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "frontend", "public", "shadiao-assets", "role", "parts")
        _mhalf = os.path.join(_mdir, "mouth_half.svg")
        _mopen = os.path.join(_mdir, "mouth_open.svg")
        _mp, _mw, _mh = _rasterize(_mhalf)
        _mp2, _mw2, _mh2 = _rasterize(_mopen)
        if _mp and _mp2 and _mw > 0:
            _mk = k
            _mw_px = max(1, int(_mw * _mk)); _mh_px = max(1, int(_mh * _mk))
            _mx = "(%s)+%.1f-%.1f" % (role_x, 256 * _mk, _mw_px / 2.0)
            _my = "(%s)+%.1f-%.1f" % (role_y, 166 * _mk, _mh_px / 2.0)
            # 台词镜全程 133ms 交替（30fps×4帧周期，对标 viseme 说话节奏，ffmpeg 8.x alpha 不支持表达式→用 enable 窗口）"
            # 半开 与 全开 两条 overlay（由 _sel 选其一：0=不显示 1=半开 2=全开）
            _labH = "s%d_mh" % shot_idx
            _labO = "s%d_mo" % shot_idx
            inputs.append((_mp, "[" + _labH + ":v]"))
            inputs.append((_mp2, "[" + _labO + ":v]"))
            segs.append("[%(lab)s:v]scale=%(w)d:%(h)d,format=rgba[%(lab)s_s];"
                        "[%(cur)s][%(lab)s_s]overlay=x='%(ox)s':y='%(oy)s':enable='lt(mod(n,4),2)'[%(lab)s]"
                        % {"lab": _labH, "w": _mw_px, "h": _mh_px, "cur": cur,
                           "ox": _mx, "oy": _my})
            segs.append("[%(lab)s:v]scale=%(w)d:%(h)d,format=rgba[%(lab)s_s];"
                        "[%(cur)s][%(lab)s_s]overlay=x='%(ox)s':y='%(oy)s':enable='gte(mod(n,4),2)'[%(lab)s]"
                        % {"lab": _labO, "w": _mw_px, "h": _mh_px, "cur": _labH,
                           "ox": _mx, "oy": _my})
            cur = _labO
            # 嘴位置随 head 摆头同步旋转（近似，锚点=head 中心）
            _hh = max(1, int(640 * k))
            _hx = "(%s)+%.1f" % (role_x, 256 * k)
            _hy = "(%s)+%.1f" % (role_y, 190 * k)
    return inputs, segs, cur


def _match_omono(idx, fx_name):
    """V1.2 拟声字匹配：按特效素材名关键词返回拟声大字素材（无匹配返回 None）。"""
    pairs = [("爆炸", "拟声字·轰"), ("闪电", "拟声字·砰"), ("电", "拟声字·砰"),
             ("冲击", "拟声字·咚"), ("速度", "拟声字·杀"), ("拳", "拟声字·砰"), ("杀", "拟声字·杀")]
    for kw, name in pairs:
        if kw in fx_name:
            return _find_by_name(idx, name)
    return None


def _build_shot(shot, idx, shot_idx, out_w, out_h, no_fx):
    """返回 (inputs, chain, end_label, audio_map, ass_lines, dur)。

    inputs=[(abs_path, 虚拟标签)]；chain 首元素引用 [0:v]，由主流程替换为实际输入索引；
    end_label = 链末端标签，供转场/字幕引用。
    """
    dur = float(shot.get("dur") or 4)
    if dur <= 0:
        dur = 4.0

    inputs = []
    chain = []
    cur = None

    # 场景背景（cover 铺底；scene 为空时从 desc 匹配场景素材）
    scene_asset = _resolve_scene(shot, idx)
    bg_path = None
    if scene_asset:
        ap = _asset_abs_path(scene_asset)
        if ap:
            bg_path, _, _ = _rasterize(ap)
    if not bg_path:
        c = _BG_COLORS[shot_idx % len(_BG_COLORS)]
        bg_path = os.path.join(CACHE_DIR, "bg_%s.png" % c.strip("#"))
        if not os.path.isfile(bg_path):
            _make_solid_png(bg_path, out_w, out_h, c)
    inputs.append((bg_path, "[0:v]"))
    cur = "s%d_bg" % shot_idx
    ap_ = _anim_params(shot, shot_idx, 0, 0, False)
    _styp = str(shot.get("shot") or "")
    _base_s = 1.5 if ("特写" in _styp or "近景" in _styp) else (1.2 if "中景" in _styp else 1.0)
    # V1.1 镜头动画：缩放推近呼吸/手持抖动/冲击震感（scale 固定景别基准 + overlay 抖动窗口）
    # V1.1 镜头动画（单元素多段，首段 [0:v] 供主流程索引替换）：
    #   scale 帧级缩放动画(eval=frame) → color 画布作主输入 → overlay 逐帧位移(推近/手持抖动/冲击震感)
    chain.append("[0:v]scale=%(w)d:%(h)d[%(end)s_f];"
                 "[%(end)s_f]scale='trunc(iw*%(b)f)':'trunc(ih*%(b)f)'[%(end)s_a];"
                 "color=c=black:s=%(w)dx%(h)d:r=25:d=%(d).3f[%(end)s_c];"
                 "[%(end)s_c][%(end)s_a]overlay=x='(W-w)/2+(%(x)s)':y='(H-h)/2+(%(y)s)',format=yuv420p[%(end)s]"
                 % {"b": _base_s, "x": ap_["bg_x"], "y": ap_["bg_y"],
                    "w": out_w, "h": out_h, "end": cur, "d": dur})

    # 事件判定（§8.5：白闪/颤抖触发条件）
    _desc0 = str(shot.get("desc") or "")
    event = (not no_fx) and any(k in _desc0 for k in ("拍桌", "砸", "撞", "摔", "怒视", "炸", "爆", "轰", "电", "雷", "击", "烧", "焦", "闪"))
    # §8.5 白闪层（打斗/爆炸等事件：2 帧 0→100%→0，全屏白 overlay；对标 hit flash 2 frames 硬规范）
    # 注意：必须拼入 chain[0]（镜头链）内部——主流程按 chain[1:] 与 inputs 一一配对，新增独立 chain 项会越界
    if event:
        _flash_lab = "s%d_flash" % shot_idx
        _newend = cur + "_fl"
        _base = chain[0]
        _cut = _base.rfind("[" + cur + "]")
        _flash_seg = (("[" + cur + "];color=c=white:s=%(w)dx%(h)d:r=25:d=%(d).3f,"
                        + "format=rgba,fade=t=in:st=0.36:d=0.05:alpha=1,fade=t=out:st=0.41:d=0.05:alpha=1[%(lab)s];"
                        + "[" + cur + "][%(lab)s]overlay=x=0:y=0[%(end)s]")
                       % {"lab": _flash_lab, "end": _newend, "w": out_w, "h": out_h, "d": dur})
        chain[0] = _base[:_cut] + _flash_seg
        cur = _newend
    # 角色（底部横排）
    desc = str(shot.get("desc") or "")
    burnt = (not no_fx) and any(k in desc for k in ("炸", "焦", "烧", "电", "雷", "击", "轰"))
    # §8.2 场景局部动效：场景链后叠加分层（窗帘/云/尘土按 keyframes 循环），再进角色
    _sl = _match_scene_layers(shot.get("scene"))
    if _sl and (not no_fx):
        _li, _ls, _lc = _render_scene_layers(_sl, shot_idx, out_w, out_h, dur, cur)
        if _ls:
            for _seg in _ls:
                chain.append(_seg)
            cur = _lc
            inputs.extend(_li)
    # G3 道具叠加（§8.5 场景道具使用）：shot.props [{name, pos:'hand'|'ground', scale?}]
    #   pos=ground 地面摆放（床/沙发/家具）；pos=hand 手持跟随角色手（武器/道具）
    for _pi, _pt in enumerate(shot.get("props") or []):
        if isinstance(_pt, str):
            _pt = {"name": _pt, "pos": "ground"}
        if _pt.get("pos") == "hand":
            continue  # hand 道具在角色链之后叠加（先不生成 input）
        _a = _find_by_name(idx, _pt.get("name"))
        if not _a:
            continue
        _ap = _asset_abs_path(_a)
        if not _ap:
            continue
        _p, _w, _h = _rasterize(_ap)
        if not _p or _w <= 0:
            continue
        _lab = "s%d_p%d" % (shot_idx, _pi)
        inputs.append((_p, "[" + _lab + ":v]"))
        _ph = int(out_h * float(_pt.get("scale") or 0.30))
        if _pt.get("pos") == "hand":
            continue  # hand 道具在角色链之后叠加（避免被角色遮挡）
        _px = "(W-w)/2"
        _py = "H-h-20"
        chain.append("[%(lab)s:v]scale=-1:%(rh)d,format=rgba[%(lab)s_s];"
                     "[%(cur)s][%(lab)s_s]overlay=x='%(px)s':y='%(py)s'[%(lab)s]"
                     % {"lab": _lab, "rh": _ph, "cur": cur, "px": _px, "py": _py})
        cur = _lab
    # §8.8 拼装角色：shot.rig 存在 → 部件合成（rig+keyframes 逐帧动画），其余 chars 仍走整卡
    _rig = shot.get("rig")
    _rig_done = False
    if _rig and isinstance(_rig, dict):
        _styp2 = str(shot.get("shot") or "")
        if "特写" in _styp2:
            role_h = int(out_h * 0.8)
        elif "近景" in _styp2:
            role_h = int(out_h * 0.75)
        elif "中景" in _styp2:
            role_h = int(out_h * 0.55)
        else:
            role_h = int(out_h * 0.4)
        _ap_ = _anim_params(shot, shot_idx, 0, 0, False)
        _inputs, _segs, _rc = _render_rig(_rig, shot, shot_idx, out_w, out_h, no_fx,
                                          _ap_["role_x"], _ap_["role_y"], role_h, dur, cur)
        if _segs:
            # 每部件一个 chain 项（对应一个 inputs 输入，主流程按序替换 [lab:v] 为数字索引）
            for _seg in _segs:
                chain.append(_seg)
            cur = _rc
            inputs.extend(_inputs)
            _rig_done = True
    if not _rig_done:
        for ci, cname in enumerate(shot.get("chars") or []):
            a = _find_by_name(idx, cname)
            if not a:
                continue
            # V1.2 形态切换：事件时刻整卡替换为焦黑变体（对标朱大镖爆炸后角色瞬间焦黑）
            if burnt and "熊猫" in str(a.get("name") or ""):
                v = _find_by_name(idx, "熊猫头·焦黑")
                if v:
                    a = v
            elif burnt:
                nm = str(a.get("name") or "")
                if nm.startswith("角色·"):
                    pass  # Twemoji 动物角色保持原样（不做焦黑替换）
                else:
                    v = _find_by_name(idx, "小人·焦黑")
                    if v:
                        a = v
            ap = _asset_abs_path(a)
            if not ap:
                continue
            p, w, h = _rasterize(ap)
            if not p or w <= 0:
                continue
            lab = "s%d_r%d" % (shot_idx, ci)
            inputs.append((p, "[" + lab + ":v]"))
            _styp3 = str(shot.get("shot") or "")
            if "特写" in _styp3:
                role_h = int(out_h * 0.8)
            elif "近景" in _styp3:
                role_h = int(out_h * 0.75)
            elif "中景" in _styp3:
                role_h = int(out_h * 0.55)
            else:
                role_h = int(out_h * 0.4)
            ap_ = _anim_params(shot, shot_idx, ci, 0, False)
            # G4 多角色横排：2+ 角色按序号均分错开（面对面/并肩），单角色不偏移
            _n = len(shot.get("chars") or [])
            if _n > 1:
                _off = (ci - (_n - 1) / 2.0) * 0.34
                ap_ = dict(ap_)
                ap_["role_x"] = "((%(rx)s))+(%(off).3f)*W" % {"rx": ap_["role_x"], "off": _off}
            chain.append("[%(lab)s:v]scale=-1:%(rh)d[%(lab)s_s];[%(cur)s][%(lab)s_s]overlay=x='%(rx)s':y='%(ry)s'[%(lab)s]"
                         % {"lab": lab, "rh": role_h, "cur": cur, "rx": ap_["role_x"], "ry": ap_["role_y"]})
            cur = lab

    # hand 道具（角色上方，手持武器/道具）：角色链后叠加
    for _pi2, _pt2 in enumerate(shot.get("props") or []):
        if isinstance(_pt2, str):
            continue
        if _pt2.get("pos") != "hand":
            continue
        _a2 = _find_by_name(idx, _pt2.get("name"))
        if not _a2:
            continue
        _ap2 = _asset_abs_path(_a2)
        if not _ap2:
            continue
        _p2, _w2, _h2 = _rasterize(_ap2)
        if not _p2 or _w2 <= 0:
            continue
        _lab2 = "s%d_h%d" % (shot_idx, _pi2)
        inputs.append((_p2, "[" + _lab2 + ":v]"))
        _ph2 = int(out_h * float(_pt2.get("scale") or 0.30))
        _pax2 = _anim_params(shot, shot_idx, 0, 0, False)
        _px2 = "((%(rx)s))+0.22*W" % {"rx": _pax2["role_x"]}
        _py2 = "((%(ry)s))+0.12*H" % {"ry": _pax2["role_y"]}
        chain.append("[%(lab)s:v]scale=-1:%(rh)d,format=rgba[%(lab)s_s];"
                     "[%(cur)s][%(lab)s_s]overlay=x='%(px)s':y='%(py)s'[%(lab)s]"
                     % {"lab": _lab2, "rh": _ph2, "cur": cur, "px": _px2, "py": _py2})
        cur = _lab2

    # 表情/FX 叠加（角色上方）：FX 素材走一次爆发+拟声字，表情素材走弹脸
    for ei, ename in enumerate(shot.get("expressions") or []):
        a = _find_by_name(idx, ename)
        if not a:
            continue
        ap = _asset_abs_path(a)
        if not ap:
            continue
        p, w, h = _rasterize(ap)
        if not p or w <= 0:
            continue
        tags = [str(t) for t in (a.get("tags") or [])]
        name = str(a.get("name") or "")
        is_fx = name.startswith("fx-") or "特效" in name or any("fx" in t.lower() or "特效" in t for t in tags)
        lab = "s%d_e%d" % (shot_idx, ei)
        inputs.append((p, "[" + lab + ":v]"))
        eh = int(out_h * 0.30)
        ap_ = _anim_params(shot, shot_idx, 0, ei, is_fx)
        if is_fx and not no_fx:
            # V1.2 FX：一次爆发（0.25s 冲 1.6 → 0.35s 缩 0）+ 弹入淡出 + 拟声字
            # §8.5 特效序列：拳风贴纸 2-3 帧缩放 0→120%（0.12s 闪现 1.2 倍 → 0.28s 缩 0），混合模式 screen/变亮（发光类）
            # 先 scale 帧动画 → pad 补到画布固定尺寸（blend/premultiply 要求同尺寸）→ fade alpha → premultiply → blend screen
            chain.append("[%(lab)s:v]scale='trunc(iw*0.35)':-1,format=rgba,"
                         "fade=t=in:st=0.18:d=0.05:alpha=1,fade=t=out:st=0.42:d=0.1:alpha=1[%(lab)s_pp];"
                         "[%(lab)s_pp]chromakey=black:0.35:0.08[%(lab)s_ck];"
                         "[%(cur)s][%(lab)s_ck]overlay=x='%(fx)s':y='%(fy)s':eval=frame,format=yuv420p[%(lab)s]"
                         % {"lab": lab, "cur": cur, "fs": ap_["fx_s"],
                            "fx": ap_["fx_x"], "fy": ap_["fx_y"], "w": out_w})
            cur = lab
            om = _match_omono(idx, name)
            if om:
                oap = _asset_abs_path(om)
                if oap:
                    op, ow, oh = _rasterize(oap)
                    if op and ow > 0:
                        olab = "s%d_o%d" % (shot_idx, ei)
                        inputs.append((op, "[" + olab + ":v]"))
                        chain.append("[%(lab)s:v]scale='trunc(iw*0.80)':-1,format=rgba,"
                                     "fade=t=in:st=0.05:d=0.05:alpha=1,fade=t=out:st=0.6:d=0.1:alpha=1[%(lab)s_s];"
                                     "[%(cur)s][%(lab)s_s]overlay=x='%(ox)s':y='%(oy)s'[%(lab)s]"
                                     % {"lab": olab, "cur": cur, "os": ap_["om_s"], "ox": ap_["om_x"], "oy": ap_["om_y"], "w": out_w})
                        cur = olab
        else:
            # V1.2 表情动画：弹脸式（0.12s 弹入 → 停留 → 0.15s 弹出消失），贴角色脸旁
            chain.append("[%(lab)s:v]scale='trunc(iw*0.50)':-1,format=rgba,"
                         "fade=t=in:st=0.05:d=0.07:alpha=1,fade=t=out:st=0.55:d=0.12:alpha=1[%(lab)s_s];"
                         "[%(cur)s][%(lab)s_s]overlay=x='%(ex)s':y='%(ey)s'[%(lab)s]"
                         % {"lab": lab, "cur": cur, "es": ap_["ex_s"], "ex": ap_["ex_x"], "ey": ap_["ex_y"], "w": out_w})
            cur = lab

    # 特效叠加（effect 关键词 -> name 以 fx- 开头的素材；no-fx 组合跳过）
    if not no_fx:
        fx_words = [t.strip() for t in re.split(r"[，,、\s]+", shot.get("effect") or "") if t.strip()]
        for fi, ft in enumerate(fx_words[:2]):
            a = _find_by_name(idx, ft)
            if not a:
                continue
            name = str(a.get("name") or "")
            tags = [str(t) for t in (a.get("tags") or [])]
            _cat = str(a.get("category") or "")
            is_fx = _cat == "fx" or name.startswith("fx-") or (("特效" in name) and _cat != "expression") or any("fx" in t.lower() or "特效" in t for t in tags)
            if not is_fx:
                continue
            ap = _asset_abs_path(a)
            if not ap:
                continue
            p, w, h = _rasterize(ap)
            if not p or w <= 0:
                continue
            lab = "s%d_f%d" % (shot_idx, fi)
            inputs.append((p, "[" + lab + ":v]"))
            fh = int(out_h * 0.28)
            ap_ = _anim_params(shot, shot_idx, 0, 0, True)
            # V1.2 特效动画：一次爆发（0.25s 冲 1.6 → 0.35s 缩 0 消失，无循环）+ 弹入淡出
            # §8.5 特效序列：拳风贴纸 2-3 帧缩放 0→120%（0.12s 闪现 1.2 倍 → 0.28s 缩 0），混合模式 screen/变亮（发光类）
            # 先 scale 帧动画 → pad 补到画布固定尺寸（blend/premultiply 要求同尺寸）→ fade alpha → premultiply → blend screen
            chain.append("[%(lab)s:v]scale='trunc(iw*0.35)':-1,format=rgba,"
                         "fade=t=in:st=0.18:d=0.05:alpha=1,fade=t=out:st=0.42:d=0.1:alpha=1[%(lab)s_pp];"
                         "[%(lab)s_pp]chromakey=black:0.35:0.08[%(lab)s_ck];"
                         "[%(cur)s][%(lab)s_ck]overlay=x='%(fx)s':y='%(fy)s':eval=frame,format=yuv420p[%(lab)s]"
                         % {"lab": lab, "cur": cur, "fs": ap_["fx_s"],
                            "fx": ap_["fx_x"], "fy": ap_["fx_y"], "w": out_w})
            cur = lab
            # V1.2 拟声字层：随特效弹入画面（对标虾仁「杀」「呼」大字技法）
            om = _match_omono(idx, str(a.get("name") or ""))
            if om:
                oap = _asset_abs_path(om)
                if oap:
                    op, ow, oh = _rasterize(oap)
                    if op and ow > 0:
                        olab = "s%d_o%d" % (shot_idx, fi)
                        inputs.append((op, "[" + olab + ":v]"))
                        chain.append("[%(lab)s:v]scale='trunc(iw*0.80)':-1,format=rgba,"
                                     "fade=t=in:st=0.05:d=0.05:alpha=1,fade=t=out:st=0.6:d=0.1:alpha=1[%(lab)s_s];"
                                     "[%(cur)s][%(lab)s_s]overlay=x='%(ox)s':y='%(oy)s'[%(lab)s]"
                                     % {"lab": olab, "cur": cur, "os": ap_["om_s"], "ox": ap_["om_x"], "oy": ap_["om_y"], "w": out_w})
                        cur = olab

    # 台词（ASS）
    ass_lines = []
    lines = (shot.get("lines") or "").strip()
    if lines:
        ass_lines.append((0.0, dur, lines))

    # 音效（镜内相对延迟，最多 3 个）
    audio_map = []
    d = 0
    for sfx in (shot.get("sfx") or [])[:3]:
        a = _find_by_name(idx, sfx)
        if not a:
            continue
        ap = _asset_abs_path(a)
        if ap and os.path.isfile(ap):
            audio_map.append((ap, d, 0.9 if d > 0 else 1.0))
            d += 350
    return inputs, chain, cur, audio_map, ass_lines, dur


def _pick_bgm(idx, rows):
    for shot in rows:
        if shot.get("bgm"):
            a = _find_by_name(idx, shot["bgm"])
            if a:
                return a
    return None


# ---------------- 渲染主流程 ----------------
def render_storyboard(render_id, storyboard_id, composition="default", width=1920, height=1080):
    """同步渲染（POST /render 在线程中调用）。返回 (status, result_url|error)。"""
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_storyboards WHERE storyboard_id=?", (storyboard_id,))
        if not row:
            return "failed", "草稿不存在"
        title = row["title"] or "未命名"
        rows = lib._clean_json(row["rows"], [])
        conn.execute(
            "INSERT INTO shadiao_render_tasks (render_id, storyboard_id, title, status, progress, params, width, height) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (render_id, storyboard_id, title, "running", 2,
             json.dumps({"composition": composition}, ensure_ascii=False), width, height))
        conn.commit()
        if not rows:
            _set_render(conn, render_id, 0, "failed", err="分镜为空，无法渲染")
            return "failed", "分镜为空"
    finally:
        conn.close()

    no_fx = composition == "no-fx"
    out_file = os.path.join(RENDER_OUT, render_id + ".mp4")

    def cancelled():
        conn = get_conn()
        try:
            r = fetch_one(conn, "SELECT cancel_flag FROM shadiao_render_tasks WHERE render_id=?", (render_id,))
            return bool(r and r["cancel_flag"])
        finally:
            conn.close()

    try:
        _set_render(None, render_id, 4)
        manifest = lib.load_manifest() or {}
        conn = get_conn()
        try:
            user_assets = [lib.clean_asset(r) for r in
                           fetch_all(conn, "SELECT * FROM shadiao_assets ORDER BY created_at DESC")]
        finally:
            conn.close()
        idx = _resolve_assets(manifest, user_assets)

        shots = []
        total = len(rows)
        for i, shot in enumerate(rows):
            if cancelled():
                _set_render(None, render_id, 0, "cancelled")
                return "cancelled", None
            shots.append(_build_shot(shot, idx, i, width, height, no_fx))
            _set_render(None, render_id, 4 + int(10 * (i + 1) / total))

        # BGM（取第一个有 bgm 的镜）
        bgm_asset = _pick_bgm(idx, rows)
        bgm_path = _asset_abs_path(bgm_asset) if bgm_asset else None

        # 各镜音效 -> 全局延迟（按镜起始累计）
        acc = 0.0
        sfx_all = []
        for (_inputs, _chain, _end, audio_map, _al, dur) in shots:
            for (p, d, v) in audio_map:
                sfx_all.append((p, int(acc * 1000) + d, v))
            acc += dur
        total_dur = acc

        # 转场（夹紧：不超任一段一半）
        if total > 1:
            trans_dur = TRANS_DEFAULT
            for (_i, _c, _e, _a, _al, d) in shots:
                trans_dur = min(trans_dur, d / 2)
            trans_dur = max(0.1, trans_dur)
        else:
            trans_dur = 0

        # 每镜转场类型（从 effect 提取）
        transitions = []
        for shot in rows[:-1]:
            words = re.split(r"[，,、\s]+", shot.get("effect") or "")
            tr = _DEFAULT_TRANSITION
            for w in words:
                if w in _TRANSITION_MAP:
                    tr = _TRANSITION_MAP[w]
                    break
            transitions.append(tr)

        # 组装命令：图片输入在前，音频输入在后
        cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
        for (_inputs, _chain, _end, _am, _al, dur) in shots:
            for (p, _lab) in _inputs:
                if p.lower().endswith(".webm"):
                    cmd += ["-stream_loop", "-1", "-t", "%.3f" % dur, "-i", p]
                else:
                    cmd += ["-loop", "1", "-framerate", str(FPS), "-t", "%.3f" % dur, "-i", p]

        fc = []
        base_idx = 0
        for i, (inputs, chain, _end, _am, _al, _d) in enumerate(shots):
            head = chain[0]
            first_in = "[%d:v]" % base_idx
            fc.append(first_in + head[head.index("]") + 1:])
            # 其余链项：把虚拟输入标签（如 [s0_r0:v]）替换为真实输入索引
            # （ffmpeg 对不存在的 label 前缀静默丢弃该 filter，必须用数字索引）
            for k, item in enumerate(chain[1:]):
                virt = inputs[k + 1][1]
                fc.append(item.replace(virt, "[%d:v]" % (base_idx + k + 1), 1))
            base_idx += len(inputs)

        # 转场链（每镜末端先统一 format=yuv420p：口型 enable overlay 后无 format，xfade 输入不匹配会崩）
        if total > 1:
            prev = shots[0][2]
            acc_t = 0.0
            for i in range(1, total):
                offset = acc_t + shots[i - 1][5] - trans_dur
                nxt = shots[i][2]
                fc.append("[%s]format=yuv420p[%s_f]" % (prev, prev))
                fc.append("[%s]format=yuv420p[%s_f]" % (nxt, nxt))
                fc.append("[%s_f][%s_f]xfade=transition=%s:duration=%.3f:offset=%.3f[v%d]"
                          % (prev, nxt, transitions[i - 1], trans_dur, offset, i))
                prev = "v%d" % i
                acc_t = offset
            final_lab = "v%d" % (total - 1)
        else:
            _e0 = shots[0][2]
            fc.append("[%s]format=yuv420p[%s_f]" % (_e0, _e0))
            final_lab = _e0 + "_f"

        # 字幕（ASS + 独立临时目录，绝对路径正斜杠 + 冒号转义）
        # 坑（实测）：libass 会把 fontsdir 内所有文件当字体加载，sub.ass 放 fontsdir 内会
        #   "Error opening memory font 'sub.ass'" fatal —— 字体目录与 ASS 文件必须分离
        ass_dir = os.path.join(RENDER_OUT, render_id)
        os.makedirs(ass_dir, exist_ok=True)
        font_dir = os.path.join(ass_dir, "fonts")
        os.makedirs(font_dir, exist_ok=True)
        font_name = _stage_font(font_dir)
        ass_file = os.path.join(ass_dir, "sub.ass")
        _build_ass(shots, font_name, ass_file, width, height, trans_dur)
        fc.append("[%s]subtitles='%s':fontsdir='%s'[vout]"
                  % (final_lab, _esc_filter_path(ass_file), _esc_filter_path(font_dir)))

        # 音频（输入索引从图片总数起）
        audio_cmd, audio_filters, has_audio = _build_audio(bgm_path, sfx_all, total_dur, base_idx)
        fc.extend(audio_filters)

        cmd += ["-filter_complex", ";".join(fc)]
        if audio_cmd:
            cmd += audio_cmd
        cmd += ["-map", "[vout]"]
        if has_audio:
            cmd += ["-map", "[a]"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "192k", "-shortest", out_file]

        _set_render(None, render_id, 30)

        try:
            import sys as _sys
            _sys.stderr.write("MAIN_FFMPEG_START ninputs=%d fc_len=%d\n" % (base_idx, len(";".join(fc))))
            _sys.stderr.flush()
        except Exception:
            pass
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        try:
            import sys as _sys
            _sys.stderr.write("MAIN_FFMPEG_RC %s\n" % (proc.returncode,))
            _sys.stderr.flush()
        except Exception:
            pass
        if cancelled():
            _set_render(None, render_id, 0, "cancelled")
            return "cancelled", None
        if proc.returncode != 0:
            full_err = proc.stderr or proc.stdout or ""
            try:
                with io.open(os.path.join(RENDER_OUT, render_id + "_err.txt"), "w", encoding="utf-8") as ef:
                    ef.write(full_err)
            except Exception:
                pass
            _set_render(None, render_id, 0, "failed", err=full_err[-600:])
            return "failed", full_err[-600:]

        if os.path.isfile(out_file) and os.path.getsize(out_file) > 0:
            url = "/file?name=shadiao/render/%s.mp4" % render_id
            _set_render(None, render_id, 100, "succeeded", result=url)
            return "succeeded", url
        _set_render(None, render_id, 0, "failed", err="渲染产物缺失")
        return "failed", "渲染产物缺失"
    except Exception as e:
        try:
            _set_render(None, render_id, 0, "failed", err=str(e)[:400])
        except Exception:
            pass
        return "failed", str(e)[:400]


def _esc_filter_path(p):
    """ffmpeg filter 参数内路径转义：正斜杠 + 冒号转义（Windows）。"""
    return p.replace("\\", "/").replace(":", "\\:")


def _set_render(conn, render_id, progress, status=None, err=None, result=None):
    """更新任务行（每次独立连接 + 退避提交，SQLite 写锁安全）。"""
    own = conn is None
    if own:
        conn = get_conn()
    try:
        sets, params = ["progress=?"], [progress]
        if status:
            sets.append("status=?"); params.append(status)
        if err is not None:
            sets.append("error_message=?"); params.append(err)
        if result:
            sets.append("result_url=?"); params.append(result)
        sets.append("updated_at=?")
        params.append(int(time.time()))
        if status in ("succeeded", "failed", "cancelled"):
            sets.append("finished_at=?")
            params.append(int(time.time()))
        params.append(render_id)
        conn.execute("UPDATE shadiao_render_tasks SET " + ",".join(sets) + " WHERE render_id=?", params)
        lib._commit(conn)
    except Exception:
        pass
    finally:
        if own:
            conn.close()


def _stage_font(ass_dir):
    """复制字体到 ASS 临时目录（固定名 font.ttf），供 fontsdir 使用。"""
    for f in ("ZCOOLKuaiLe.ttf", "ZCOOLXiaoWei.ttf", "NotoSansSC.ttf"):
        p = os.path.join(lib.ROOT, "frontend", "public", "shadiao-assets", "font", f)
        if os.path.isfile(p):
            dst = os.path.join(ass_dir, "font.ttf")
            try:
                if not os.path.isfile(dst):
                    shutil.copy2(p, dst)
            except Exception:
                pass
            return "font.ttf"
    return "Arial"


def _build_ass(shots, font_name, out_path, out_w, out_h, trans_dur=1.0):
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: %d" % out_w, "PlayResY: %d" % out_h,
             "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             "Style: HuaZi,%s,86,&H0000FFFF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,7,3,2,60,60,30,1" % font_name,
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    t = 0.0
    n = len(shots)
    for idx, (_i, _c, _e, _am, ass_lines, dur) in enumerate(shots):
        for (s, e, text) in ass_lines:
            e_lim = dur - (trans_dur if idx < n - 1 else 0.0)
            end = min(e, e_lim)
            if end <= s:
                continue
            lines.append("Dialogue: 0,%s,%s,HuaZi,,0,0,0,,%s"
                         % (_ass_ts(t + s), _ass_ts(t + end), text.replace("\n", "\\N")))
        t += dur - (trans_dur if idx < n - 1 else 0.0)
    with io.open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _ass_ts(sec):
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def _build_audio(bgm_path, sfx_all, total_dur, in_idx):
    """音频链：BGM 循环铺底 + 音效 adelay -> amix -> 尾部 afade。返回 (cmd_args, filters, has_audio)。"""
    cmd, filters = [], []
    mix_in = []
    idx = in_idx
    if bgm_path:
        cmd += ["-stream_loop", "-1", "-i", bgm_path]
        filters.append("[%d:a]atrim=0:%.3f,volume=0.5[bgm]" % (idx, total_dur))
        mix_in.append("[bgm]")
        idx += 1
    for i, (path, delay_ms, vol) in enumerate(sfx_all):
        cmd += ["-i", path]
        lab = "sfx%d" % i
        filters.append("[%d:a]adelay=%d:all=1,volume=%.2f[%s]" % (idx, delay_ms, vol, lab))
        mix_in.append("[%s]" % lab)
        idx += 1
    if mix_in:
        if len(mix_in) == 1:
            filters.append("%s[aout]" % mix_in[0])
        else:
            filters.append("%samix=inputs=%d:normalize=0[aout]" % ("".join(mix_in), len(mix_in)))
        filters.append("[aout]afade=t=out:st=%.2f:d=0.5[a]" % max(0, total_dur - 0.6))
        return cmd, filters, True
    return cmd, filters, False


# ---------------- 任务启动（线程） ----------------
def start_render(storyboard_id, composition="default", width=1920, height=1080):
    """POST /render：生成 render_id 并入队（后台线程跑 render_storyboard）。"""
    render_id = "rnd_%d" % int(time.time() * 1000)

    def _run():
        render_storyboard(render_id, storyboard_id, composition, width, height)

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return render_id


def cancel_render(render_id):
    conn = get_conn()
    try:
        row = fetch_one(conn, "SELECT * FROM shadiao_render_tasks WHERE render_id=?", (render_id,))
        if not row:
            return False
        conn.execute("UPDATE shadiao_render_tasks SET cancel_flag=1, updated_at=? WHERE render_id=?",
                     (int(time.time()), render_id))
        conn.commit()
        return True
    finally:
        conn.close()
