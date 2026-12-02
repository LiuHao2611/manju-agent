# -*- coding: utf-8 -*-
"""沙雕动画 · 骨骼引擎 V2 后端渲染（对标 Spine Runtimes，与前端 rigPresets/rigMath/rigEngine 同构）

world = 2x2 仿射矩阵 {a,b,c,d,tx,ty}：x' = a*x + b*y + tx, y' = c*x + d*y + ty
本地矩阵：a=cos(rot)*sx, b=cos(rot+90)*sy, c=sin(rot)*sx, d=sin(rot+90)*sy
child world = parent_matrix × local_matrix（位移先算再乘）
"""
import json
import math
import os
import subprocess
import tempfile

from PIL import Image

# ---- 素材根（前端 public 同源，保证所见即所得）----
_FRONTEND_PUBLIC = os.path.normpath(os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "frontend", "public"))

_V2_PART_BASE = "shadiao-assets/role/parts_qb/girl_pink_bone_ready/"

# ---- 15 骨定义（与前端 rigPresets.GIRL_BONE_DEF 一致）----
_V2_BONES = [
    {"name": "root", "parent": None, "x": 256, "y": 320, "length": 0},
    {"name": "body", "parent": "root", "x": 0, "y": 0, "length": 26},
    {"name": "head", "parent": "body", "x": 0, "y": -26, "length": 14},
    {"name": "arm_l_upper", "parent": "body", "x": -12, "y": -14, "length": 16},
    {"name": "arm_l_lower", "parent": "arm_l_upper", "x": 0, "y": 16, "length": 14},
    {"name": "arm_l_hand", "parent": "arm_l_lower", "x": 0, "y": 14, "length": 6},
    {"name": "arm_r_upper", "parent": "body", "x": 12, "y": -14, "length": 16},
    {"name": "arm_r_lower", "parent": "arm_r_upper", "x": 0, "y": 16, "length": 14},
    {"name": "arm_r_hand", "parent": "arm_r_lower", "x": 0, "y": 14, "length": 6},
    {"name": "leg_l_upper", "parent": "body", "x": -7, "y": 24, "length": 18},
    {"name": "leg_l_lower", "parent": "leg_l_upper", "x": 0, "y": 18, "length": 16},
    {"name": "leg_l_foot", "parent": "leg_l_lower", "x": 0, "y": 16, "length": 8},
    {"name": "leg_r_upper", "parent": "body", "x": 7, "y": 24, "length": 18},
    {"name": "leg_r_lower", "parent": "leg_r_upper", "x": 0, "y": 18, "length": 16},
    {"name": "leg_r_foot", "parent": "leg_r_lower", "x": 0, "y": 16, "length": 8},
]

# ---- 14 slot（与前端一致；表情由 rig.face 换 head src）----
def _slot(name, bone, file, pvx, pvy, z):
    return {"name": name, "bone": bone, "src": _V2_PART_BASE + file,
            "pivotX": pvx, "pivotY": pvy, "z": z}

_V2_SLOTS = [
    _slot("body", "body", "body.png", 0.5, 0.42, 0),
    _slot("arm_r_upper", "arm_r_upper", "arm_r_upper.png", 0.5, 0.14, 1),
    _slot("arm_r_lower", "arm_r_lower", "arm_r_lower.png", 0.5, 0.14, 2),
    _slot("arm_r_hand", "arm_r_hand", "arm_r_hand.png", 0.5, 0.35, 3),
    _slot("arm_l_upper", "arm_l_upper", "arm_l_upper.png", 0.5, 0.14, 4),
    _slot("arm_l_lower", "arm_l_lower", "arm_l_lower.png", 0.5, 0.14, 5),
    _slot("arm_l_hand", "arm_l_hand", "arm_l_hand.png", 0.5, 0.35, 6),
    _slot("leg_l_upper", "leg_l_upper", "leg_l_upper.png", 0.5, 0.12, 7),
    _slot("leg_l_lower", "leg_l_lower", "leg_l_lower.png", 0.5, 0.12, 8),
    _slot("leg_l_foot", "leg_l_foot", "leg_l_foot.png", 0.5, 0.2, 9),
    _slot("leg_r_upper", "leg_r_upper", "leg_r_upper.png", 0.5, 0.12, 10),
    _slot("leg_r_lower", "leg_r_lower", "leg_r_lower.png", 0.5, 0.12, 11),
    _slot("leg_r_foot", "leg_r_foot", "leg_r_foot.png", 0.5, 0.2, 12),
    _slot("head", "head", "head.png", 0.5, 0.5, 13),
]

_V2_FACES = {"normal": "head.png", "happy": "head_happy.png", "angry": "head_angry.png",
             "shock": "head_shock.png", "sad": "head_sad.png"}

# ---- 17 动作模组（与前端 rigPresets.RIG_ACTIONS 逐字一致）----
_V2_ACTIONS = [
    {"name": "站姿", "mode": "static", "pose": {}},
    {"name": "叉腰", "mode": "static", "pose": {
        "arm_l_upper": {"rotation": 70}, "arm_l_lower": {"rotation": -115}, "arm_l_hand": {"rotation": -10},
        "arm_r_upper": {"rotation": -70}, "arm_r_lower": {"rotation": 115}, "arm_r_hand": {"rotation": 10},
        "head": {"rotation": 6}}},
    {"name": "敬礼", "mode": "static", "pose": {
        "arm_r_upper": {"rotation": -95}, "arm_r_lower": {"rotation": 10}, "arm_r_hand": {"rotation": 0},
        "arm_l_upper": {"rotation": 55}, "arm_l_lower": {"rotation": 95}, "arm_l_hand": {"rotation": 0},
        "head": {"rotation": -3}}},
    {"name": "抱臂", "mode": "static", "pose": {
        "arm_l_upper": {"rotation": 45}, "arm_l_lower": {"rotation": 130}, "arm_l_hand": {"rotation": 20},
        "arm_r_upper": {"rotation": -45}, "arm_r_lower": {"rotation": -130}, "arm_r_hand": {"rotation": -20},
        "body": {"rotation": 3}}},
    {"name": "瘫坐", "mode": "static", "pose": {
        "body": {"rotation": -20, "dy": 40}, "head": {"rotation": 8},
        "leg_l_upper": {"rotation": 60}, "leg_l_lower": {"rotation": -15},
        "leg_r_upper": {"rotation": 60}, "leg_r_lower": {"rotation": -15},
        "arm_l_upper": {"rotation": 25}, "arm_l_lower": {"rotation": 45},
        "arm_r_upper": {"rotation": -25}, "arm_r_lower": {"rotation": -45}}},
    {"name": "挥手", "mode": "dynamic", "duration": 1.6, "loop": True, "tracks": {
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.25, "rotation": -100}, {"t": 0.45, "rotation": -85},
                        {"t": 0.7, "rotation": -105}, {"t": 0.9, "rotation": -82}, {"t": 1.2, "rotation": -105},
                        {"t": 1.45, "rotation": -85}, {"t": 1.6, "rotation": -100}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.25, "rotation": 15}, {"t": 0.45, "rotation": 55},
                        {"t": 0.7, "rotation": 15}, {"t": 0.9, "rotation": 60}, {"t": 1.2, "rotation": 15},
                        {"t": 1.45, "rotation": 55}, {"t": 1.6, "rotation": 15}],
        "arm_r_hand": [{"t": 0, "rotation": 0}, {"t": 0.25, "rotation": 40}, {"t": 0.7, "rotation": -30},
                       {"t": 1.2, "rotation": 40}, {"t": 1.6, "rotation": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": 8}, {"t": 0.8, "rotation": -6},
                 {"t": 1.2, "rotation": 8}, {"t": 1.6, "rotation": 0}],
        "body": [{"t": 0, "dy": 0}, {"t": 0.4, "dy": -4}, {"t": 0.8, "dy": 0},
                 {"t": 1.2, "dy": -4}, {"t": 1.6, "dy": 0}]}},
    {"name": "走路", "mode": "dynamic", "duration": 1.2, "loop": True, "tracks": {
        "leg_l_upper": [{"t": 0, "rotation": 25}, {"t": 0.3, "rotation": -25}, {"t": 0.6, "rotation": 25},
                        {"t": 0.9, "rotation": -25}, {"t": 1.2, "rotation": 25}],
        "leg_l_lower": [{"t": 0, "rotation": 40}, {"t": 0.3, "rotation": 10}, {"t": 0.6, "rotation": 40},
                        {"t": 0.9, "rotation": 10}, {"t": 1.2, "rotation": 40}],
        "leg_l_foot": [{"t": 0, "rotation": -10}, {"t": 0.3, "rotation": 15}, {"t": 0.6, "rotation": -10},
                       {"t": 0.9, "rotation": 15}, {"t": 1.2, "rotation": -10}],
        "leg_r_upper": [{"t": 0, "rotation": -25}, {"t": 0.3, "rotation": 25}, {"t": 0.6, "rotation": -25},
                        {"t": 0.9, "rotation": 25}, {"t": 1.2, "rotation": -25}],
        "leg_r_lower": [{"t": 0, "rotation": 10}, {"t": 0.3, "rotation": 40}, {"t": 0.6, "rotation": 10},
                        {"t": 0.9, "rotation": 40}, {"t": 1.2, "rotation": 10}],
        "leg_r_foot": [{"t": 0, "rotation": 15}, {"t": 0.3, "rotation": -10}, {"t": 0.6, "rotation": 15},
                       {"t": 0.9, "rotation": -10}, {"t": 1.2, "rotation": 15}],
        "arm_l_upper": [{"t": 0, "rotation": 20}, {"t": 0.3, "rotation": -20}, {"t": 0.6, "rotation": 20},
                        {"t": 0.9, "rotation": -20}, {"t": 1.2, "rotation": 20}],
        "arm_l_lower": [{"t": 0, "rotation": -15}, {"t": 0.3, "rotation": 10}, {"t": 0.6, "rotation": -15},
                        {"t": 0.9, "rotation": 10}, {"t": 1.2, "rotation": -15}],
        "arm_r_upper": [{"t": 0, "rotation": -20}, {"t": 0.3, "rotation": 20}, {"t": 0.6, "rotation": -20},
                        {"t": 0.9, "rotation": 20}, {"t": 1.2, "rotation": -20}],
        "arm_r_lower": [{"t": 0, "rotation": 10}, {"t": 0.3, "rotation": -15}, {"t": 0.6, "rotation": 10},
                        {"t": 0.9, "rotation": -15}, {"t": 1.2, "rotation": 10}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.15, "rotation": 2, "dy": -6}, {"t": 0.3, "rotation": -2, "dy": 0},
                 {"t": 0.45, "rotation": 2, "dy": -6}, {"t": 0.6, "rotation": 0, "dy": 0}, {"t": 0.75, "rotation": 2, "dy": -6},
                 {"t": 0.9, "rotation": -2, "dy": 0}, {"t": 1.05, "rotation": 2, "dy": -6}, {"t": 1.2, "rotation": 0, "dy": 0}]}},
    {"name": "跑步", "mode": "dynamic", "duration": 1.0, "loop": True, "tracks": {
        "leg_l_upper": [{"t": 0, "rotation": 45}, {"t": 0.25, "rotation": -35}, {"t": 0.5, "rotation": 45},
                        {"t": 0.75, "rotation": -35}, {"t": 1, "rotation": 45}],
        "leg_l_lower": [{"t": 0, "rotation": 60}, {"t": 0.25, "rotation": 20}, {"t": 0.5, "rotation": 60},
                        {"t": 0.75, "rotation": 20}, {"t": 1, "rotation": 60}],
        "leg_l_foot": [{"t": 0, "rotation": -20}, {"t": 0.25, "rotation": 20}, {"t": 0.5, "rotation": -20},
                       {"t": 0.75, "rotation": 20}, {"t": 1, "rotation": -20}],
        "leg_r_upper": [{"t": 0, "rotation": -35}, {"t": 0.25, "rotation": 45}, {"t": 0.5, "rotation": -35},
                        {"t": 0.75, "rotation": 45}, {"t": 1, "rotation": -35}],
        "leg_r_lower": [{"t": 0, "rotation": 20}, {"t": 0.25, "rotation": 60}, {"t": 0.5, "rotation": 20},
                        {"t": 0.75, "rotation": 60}, {"t": 1, "rotation": 20}],
        "leg_r_foot": [{"t": 0, "rotation": 20}, {"t": 0.25, "rotation": -20}, {"t": 0.5, "rotation": 20},
                       {"t": 0.75, "rotation": -20}, {"t": 1, "rotation": 20}],
        "arm_l_upper": [{"t": 0, "rotation": 45}, {"t": 0.25, "rotation": -40}, {"t": 0.5, "rotation": 45},
                        {"t": 0.75, "rotation": -40}, {"t": 1, "rotation": 45}],
        "arm_r_upper": [{"t": 0, "rotation": -40}, {"t": 0.25, "rotation": 45}, {"t": 0.5, "rotation": -40},
                        {"t": 0.75, "rotation": 45}, {"t": 1, "rotation": -40}],
        "body": [{"t": 0, "rotation": -12, "dy": -8}, {"t": 0.25, "rotation": -12, "dy": 0},
                 {"t": 0.5, "rotation": -12, "dy": -8}, {"t": 0.75, "rotation": -12, "dy": 0},
                 {"t": 1, "rotation": -12, "dy": -8}]}},
    {"name": "跳跃", "mode": "dynamic", "duration": 1.4, "loop": True, "tracks": {
        "body": [{"t": 0, "dy": 0}, {"t": 0.3, "dy": -26}, {"t": 0.6, "dy": -34},
                 {"t": 0.9, "dy": -10}, {"t": 1.4, "dy": 0}],
        "leg_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 25}, {"t": 0.6, "rotation": 40},
                        {"t": 0.9, "rotation": 10}, {"t": 1.4, "rotation": 0}],
        "leg_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 70}, {"t": 0.6, "rotation": 80},
                        {"t": 0.9, "rotation": 30}, {"t": 1.4, "rotation": 0}],
        "leg_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -25}, {"t": 0.6, "rotation": -40},
                        {"t": 0.9, "rotation": -10}, {"t": 1.4, "rotation": 0}],
        "leg_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -70}, {"t": 0.6, "rotation": -80},
                        {"t": 0.9, "rotation": -30}, {"t": 1.4, "rotation": 0}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 150}, {"t": 0.6, "rotation": 160},
                        {"t": 0.9, "rotation": 60}, {"t": 1.4, "rotation": 0}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 20}, {"t": 0.6, "rotation": 30},
                        {"t": 0.9, "rotation": 60}, {"t": 1.4, "rotation": 0}],
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -150}, {"t": 0.6, "rotation": -160},
                        {"t": 0.9, "rotation": -60}, {"t": 1.4, "rotation": 0}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -20}, {"t": 0.6, "rotation": -30},
                        {"t": 0.9, "rotation": -60}, {"t": 1.4, "rotation": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.6, "rotation": -4}, {"t": 1.4, "rotation": 0}]}},
    {"name": "欢呼", "mode": "dynamic", "duration": 2.0, "loop": True, "tracks": {
        "body": [{"t": 0, "dy": 0}, {"t": 0.25, "dy": -22}, {"t": 0.5, "dy": 0}, {"t": 0.75, "dy": -22},
                 {"t": 1.0, "dy": 0}, {"t": 1.25, "dy": -22}, {"t": 1.5, "dy": 0}, {"t": 1.75, "dy": -22}, {"t": 2.0, "dy": 0}],
        "leg_l_upper": [{"t": 0, "rotation": 15}, {"t": 0.25, "rotation": -15}, {"t": 0.5, "rotation": 15},
                        {"t": 0.75, "rotation": -15}, {"t": 1.0, "rotation": 15}, {"t": 1.25, "rotation": -15},
                        {"t": 1.5, "rotation": 15}, {"t": 1.75, "rotation": -15}, {"t": 2.0, "rotation": 15}],
        "leg_l_lower": [{"t": 0, "rotation": 35}, {"t": 0.25, "rotation": 5}, {"t": 0.5, "rotation": 35},
                        {"t": 0.75, "rotation": 5}, {"t": 1.0, "rotation": 35}, {"t": 1.25, "rotation": 5},
                        {"t": 1.5, "rotation": 35}, {"t": 1.75, "rotation": 5}, {"t": 2.0, "rotation": 35}],
        "leg_r_upper": [{"t": 0, "rotation": -15}, {"t": 0.25, "rotation": 15}, {"t": 0.5, "rotation": -15},
                        {"t": 0.75, "rotation": 15}, {"t": 1.0, "rotation": -15}, {"t": 1.25, "rotation": 15},
                        {"t": 1.5, "rotation": -15}, {"t": 1.75, "rotation": 15}, {"t": 2.0, "rotation": -15}],
        "leg_r_lower": [{"t": 0, "rotation": 5}, {"t": 0.25, "rotation": 35}, {"t": 0.5, "rotation": 5},
                        {"t": 0.75, "rotation": 35}, {"t": 1.0, "rotation": 5}, {"t": 1.25, "rotation": 35},
                        {"t": 1.5, "rotation": 5}, {"t": 1.75, "rotation": 35}, {"t": 2.0, "rotation": 5}],
        "arm_l_upper": [{"t": 0, "rotation": -160}, {"t": 0.5, "rotation": -120}, {"t": 1.0, "rotation": -160},
                        {"t": 1.5, "rotation": -120}, {"t": 2.0, "rotation": -160}],
        "arm_l_lower": [{"t": 0, "rotation": 20}, {"t": 0.5, "rotation": 45}, {"t": 1.0, "rotation": 20},
                        {"t": 1.5, "rotation": 45}, {"t": 2.0, "rotation": 20}],
        "arm_r_upper": [{"t": 0, "rotation": 160}, {"t": 0.5, "rotation": 120}, {"t": 1.0, "rotation": 160},
                        {"t": 1.5, "rotation": 120}, {"t": 2.0, "rotation": 160}],
        "arm_r_lower": [{"t": 0, "rotation": -20}, {"t": 0.5, "rotation": -45}, {"t": 1.0, "rotation": -20},
                        {"t": 1.5, "rotation": -45}, {"t": 2.0, "rotation": -20}],
        "head": [{"t": 0, "rotation": 5}, {"t": 0.5, "rotation": -5}, {"t": 1.0, "rotation": 5},
                 {"t": 1.5, "rotation": -5}, {"t": 2.0, "rotation": 5}]}},
    {"name": "出拳", "mode": "dynamic", "duration": 1.6, "loop": False, "tracks": {
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": -80}, {"t": 0.35, "rotation": -60},
                        {"t": 0.55, "rotation": -85}, {"t": 0.8, "rotation": 0}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": 10}, {"t": 0.35, "rotation": 40},
                        {"t": 0.55, "rotation": 5}, {"t": 0.8, "rotation": 0}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": 30}, {"t": 0.5, "rotation": 45}, {"t": 0.8, "rotation": 0}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": 60}, {"t": 0.5, "rotation": 80}, {"t": 0.8, "rotation": 0}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.15, "rotation": 4, "dy": -4}, {"t": 0.35, "rotation": -2, "dy": 0},
                 {"t": 0.55, "rotation": 4, "dy": -4}, {"t": 0.8, "rotation": 0, "dy": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.15, "rotation": 6}, {"t": 0.35, "rotation": -2},
                 {"t": 0.55, "rotation": 6}, {"t": 0.8, "rotation": 0}]}},
    {"name": "受击", "mode": "dynamic", "duration": 1.2, "loop": False, "tracks": {
        "head": [{"t": 0, "rotation": 0}, {"t": 0.2, "rotation": -25}, {"t": 0.5, "rotation": 15},
                 {"t": 0.8, "rotation": -12}, {"t": 1.2, "rotation": -20}],
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.2, "rotation": 8, "dy": 8}, {"t": 0.5, "rotation": -4, "dy": 4},
                 {"t": 0.8, "rotation": 6, "dy": 8}, {"t": 1.2, "rotation": 4, "dy": 6}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 60}, {"t": 1.2, "rotation": 45}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 50}, {"t": 1.2, "rotation": 40}],
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -60}, {"t": 1.2, "rotation": -45}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -50}, {"t": 1.2, "rotation": -40}]}},
    {"name": "转圈", "mode": "dynamic", "duration": 2.0, "loop": True, "tracks": {
        "root": [{"t": 0, "rotation": 0}, {"t": 0.5, "rotation": 90}, {"t": 1.0, "rotation": 180},
                 {"t": 1.5, "rotation": 270}, {"t": 2.0, "rotation": 360}],
        "arm_l_upper": [{"t": 0, "rotation": 80}, {"t": 2.0, "rotation": 80}],
        "arm_l_lower": [{"t": 0, "rotation": 10}, {"t": 2.0, "rotation": 10}],
        "arm_r_upper": [{"t": 0, "rotation": -80}, {"t": 2.0, "rotation": -80}],
        "arm_r_lower": [{"t": 0, "rotation": -10}, {"t": 2.0, "rotation": -10}]}},
    {"name": "倒地", "mode": "dynamic", "duration": 1.6, "loop": False, "tracks": {
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.4, "rotation": -30, "dy": 10}, {"t": 0.8, "rotation": -70, "dy": 30},
                 {"t": 1.2, "rotation": -90, "dy": 60}, {"t": 1.6, "rotation": -90, "dy": 60}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": 15}, {"t": 1.6, "rotation": 20}],
        "arm_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": 120}, {"t": 1.6, "rotation": 140}],
        "arm_l_lower": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": 40}, {"t": 1.6, "rotation": 50}],
        "arm_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": -120}, {"t": 1.6, "rotation": -140}],
        "arm_r_lower": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": -40}, {"t": 1.6, "rotation": -50}],
        "leg_l_upper": [{"t": 0, "rotation": 0}, {"t": 0.8, "rotation": -40}, {"t": 1.6, "rotation": -30}],
        "leg_r_upper": [{"t": 0, "rotation": 0}, {"t": 0.8, "rotation": 40}, {"t": 1.6, "rotation": 30}]}},
    {"name": "弹跳", "mode": "dynamic", "duration": 1.0, "loop": True, "tracks": {
        "body": [{"t": 0, "dy": 0}, {"t": 0.12, "dy": -18}, {"t": 0.25, "dy": 0}, {"t": 0.37, "dy": -18},
                 {"t": 0.5, "dy": 0}, {"t": 0.62, "dy": -18}, {"t": 0.75, "dy": 0}, {"t": 0.87, "dy": -18}, {"t": 1.0, "dy": 0}],
        "leg_l_lower": [{"t": 0, "rotation": 30}, {"t": 0.12, "rotation": 45}, {"t": 0.25, "rotation": 30},
                        {"t": 0.37, "rotation": 45}, {"t": 0.5, "rotation": 30}, {"t": 0.62, "rotation": 45},
                        {"t": 0.75, "rotation": 30}, {"t": 0.87, "rotation": 45}, {"t": 1.0, "rotation": 30}],
        "leg_r_lower": [{"t": 0, "rotation": -30}, {"t": 0.12, "rotation": -45}, {"t": 0.25, "rotation": -30},
                        {"t": 0.37, "rotation": -45}, {"t": 0.5, "rotation": -30}, {"t": 0.62, "rotation": -45},
                        {"t": 0.75, "rotation": -30}, {"t": 0.87, "rotation": -45}, {"t": 1.0, "rotation": -30}],
        "arm_l_upper": [{"t": 0, "rotation": 30}, {"t": 0.12, "rotation": 40}, {"t": 0.25, "rotation": 30},
                        {"t": 0.37, "rotation": 40}, {"t": 0.5, "rotation": 30}, {"t": 0.62, "rotation": 40},
                        {"t": 0.75, "rotation": 30}, {"t": 0.87, "rotation": 40}, {"t": 1.0, "rotation": 30}],
        "arm_r_upper": [{"t": 0, "rotation": -30}, {"t": 0.12, "rotation": -40}, {"t": 0.25, "rotation": -30},
                        {"t": 0.37, "rotation": -40}, {"t": 0.5, "rotation": -30}, {"t": 0.62, "rotation": -40},
                        {"t": 0.75, "rotation": -30}, {"t": 0.87, "rotation": -40}, {"t": 1.0, "rotation": -30}]}},
    {"name": "晕眩", "mode": "dynamic", "duration": 1.8, "loop": True, "tracks": {
        "body": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": 12}, {"t": 0.6, "rotation": -12}, {"t": 0.9, "rotation": 12},
                 {"t": 1.2, "rotation": -12}, {"t": 1.5, "rotation": 6}, {"t": 1.8, "rotation": 0}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.3, "rotation": -18}, {"t": 0.6, "rotation": 18}, {"t": 0.9, "rotation": -18},
                 {"t": 1.2, "rotation": 18}, {"t": 1.5, "rotation": -10}, {"t": 1.8, "rotation": 0}],
        "arm_l_upper": [{"t": 0, "rotation": 60}, {"t": 1.8, "rotation": 60}],
        "arm_l_lower": [{"t": 0, "rotation": 30}, {"t": 1.8, "rotation": 30}],
        "arm_r_upper": [{"t": 0, "rotation": -60}, {"t": 1.8, "rotation": -60}],
        "arm_r_lower": [{"t": 0, "rotation": -30}, {"t": 1.8, "rotation": -30}]}},
    {"name": "舞动", "mode": "dynamic", "duration": 1.6, "loop": True, "tracks": {
        "body": [{"t": 0, "rotation": 0, "dy": 0}, {"t": 0.2, "rotation": 10, "dy": -8}, {"t": 0.4, "rotation": 0, "dy": 0},
                 {"t": 0.6, "rotation": -10, "dy": -8}, {"t": 0.8, "rotation": 0, "dy": 0}, {"t": 1.0, "rotation": 10, "dy": -8},
                 {"t": 1.2, "rotation": 0, "dy": 0}, {"t": 1.4, "rotation": -10, "dy": -8}, {"t": 1.6, "rotation": 0, "dy": 0}],
        "arm_l_upper": [{"t": 0, "rotation": 40}, {"t": 0.4, "rotation": 90}, {"t": 0.8, "rotation": 40},
                        {"t": 1.2, "rotation": 90}, {"t": 1.6, "rotation": 40}],
        "arm_l_lower": [{"t": 0, "rotation": 60}, {"t": 0.4, "rotation": 20}, {"t": 0.8, "rotation": 60},
                        {"t": 1.2, "rotation": 20}, {"t": 1.6, "rotation": 60}],
        "arm_r_upper": [{"t": 0, "rotation": -90}, {"t": 0.4, "rotation": -40}, {"t": 0.8, "rotation": -90},
                        {"t": 1.2, "rotation": -40}, {"t": 1.6, "rotation": -90}],
        "arm_r_lower": [{"t": 0, "rotation": -20}, {"t": 0.4, "rotation": -60}, {"t": 0.8, "rotation": -20},
                        {"t": 1.2, "rotation": -60}, {"t": 1.6, "rotation": -20}],
        "head": [{"t": 0, "rotation": 0}, {"t": 0.4, "rotation": 12}, {"t": 0.8, "rotation": 0},
                 {"t": 1.2, "rotation": -12}, {"t": 1.6, "rotation": 0}]}},
]

_V2_ACT_BY_NAME = {a["name"]: a for a in _V2_ACTIONS}

# ---- Spine 数学：世界矩阵 ----
def _v2_world(bones_map, order):
    for name in order:
        b = bones_map[name]
        p = bones_map.get(b["parent"]) if b.get("parent") else None
        deg = b.get("rotation", 0)
        sx = b.get("scaleX", 1)
        sy = b.get("scaleY", 1)
        rx = math.radians(deg + b.get("shearX", 0))
        ry = math.radians(deg + 90 + b.get("shearY", 0))
        a = math.cos(rx) * sx
        bb = math.cos(ry) * sy
        c = math.sin(rx) * sx
        d = math.sin(ry) * sy
        if p is None:
            b["w"] = {"a": a, "b": bb, "c": c, "d": d, "tx": b.get("x", 0), "ty": b.get("y", 0)}
        else:
            pw = p["w"]
            tx = pw["a"] * b.get("x", 0) + pw["b"] * b.get("y", 0) + pw["tx"]
            ty = pw["c"] * b.get("x", 0) + pw["d"] * b.get("y", 0) + pw["ty"]
            b["w"] = {"a": pw["a"] * a + pw["b"] * c, "b": pw["a"] * bb + pw["b"] * d,
                      "c": pw["c"] * a + pw["d"] * c, "d": pw["c"] * bb + pw["d"] * d,
                      "tx": tx, "ty": ty}
    return bones_map

# ---- 关键帧采样（静态 pose / 动态 tracks；loop 取模；线性插值）----
def _v2_eval_st(act, t):
    st = {}
    if not act:
        return st
    if act["mode"] == "static":
        return dict(act.get("pose") or {})
    dur = act.get("duration") or 1.0
    if act.get("loop"):
        t = t % dur
    for p, kfs in (act.get("tracks") or {}).items():
        if not kfs:
            continue
        if t <= kfs[0]["t"]:
            st[p] = {k: v for k, v in kfs[0].items() if k != "t"}
            continue
        if t >= kfs[-1]["t"]:
            st[p] = {k: v for k, v in kfs[-1].items() if k != "t"}
            continue
        for i in range(len(kfs) - 1):
            a, b = kfs[i], kfs[i + 1]
            if a["t"] <= t <= b["t"]:
                span = (b["t"] - a["t"]) or 1e-6
                f = (t - a["t"]) / span
                out = {}
                for k in ("rotation", "dy", "dx", "scaleX", "scaleY"):
                    if k in a or k in b:
                        av = a.get(k, 0)
                        bv = b.get(k, 0)
                        if k == "rotation":
                            # 最短弧（与前端 shortestArc 一致）
                            d = (bv - av) % 360
                            if d > 180:
                                d -= 360
                            if d < -180:
                                d += 360
                            out[k] = av + d * f
                        else:
                            out[k] = av + (bv - av) * f
                st[p] = out
                break
    return st

# ---- slot 渲染（PIL：旋转 + 缩放近似世界矩阵；与前端 canvas transform 等效）----
def _v2_draw_slot(cv, slot, bones_map, imgs):
    b = bones_map.get(slot["bone"])
    if not b:
        return
    wm = b["w"]
    img = imgs.get(slot["src"])
    if img is None:
        return
    px = slot.get("pivotX", 0.5) * img.width
    py = slot.get("pivotY", 0.5) * img.height
    ang = math.degrees(math.atan2(wm["c"], wm["a"]))
    sx = math.hypot(wm["a"], wm["c"])
    sy = math.hypot(wm["b"], wm["d"])
    w_ = max(1, int(round(img.width * sx)))
    h_ = max(1, int(round(img.height * sy)))
    layer = img.resize((w_, h_), Image.BILINEAR)
    cx = int(round(px * sx))
    cy = int(round(py * sy))
    iw, ih = w_, h_
    tmp = Image.new("RGBA", (iw * 2, ih * 2), (0, 0, 0, 0))
    tmp.alpha_composite(layer, (iw // 2, ih // 2))
    tmp = tmp.rotate(-ang, resample=Image.BILINEAR, center=(iw // 2 + cx, ih // 2 + cy))
    cv.alpha_composite(tmp, (int(round(wm["tx"] - cx)) - iw // 2, int(round(wm["ty"] - cy)) - ih // 2))


def render_bone_v2_frames_dir(rig, dur, out_w, out_h, fps=20):
    """逐帧渲染骨骼 V2 角色 → PNG 帧序列目录。rig: { action, tracks?, loop_dur?, face?, parts_base? }
    返回临时目录路径（含 f_%05d.png）；失败返回 None。"""
    try:
        from features import shadiao_render as _sr
    except Exception:
        import shadiao_render as _sr
    from PIL import Image as _PIL
    action_name = rig.get("action") or "站姿"
    act = _V2_ACT_BY_NAME.get(action_name, _V2_ACT_BY_NAME["站姿"])
    tracks = rig.get("tracks") or act.get("tracks") or {}
    loop_dur = rig.get("loop_dur") or (act.get("duration") if act.get("loop") else 0)
    face = rig.get("face") or "normal"
    parts_base = rig.get("parts_base") or _V2_PART_BASE
    if not parts_base.endswith("/"):
        parts_base += "/"
    abs_base = os.path.join(_FRONTEND_PUBLIC, parts_base)

    bones_map = {}
    order = []
    for bd in _V2_BONES:
        b = dict(bd)
        b.setdefault("rotation", 0)
        b.setdefault("scaleX", 1)
        b.setdefault("scaleY", 1)
        b.setdefault("shearX", 0)
        b.setdefault("shearY", 0)
        bones_map[b["name"]] = b
        order.append(b["name"])

    slots = []
    for sd in _V2_SLOTS:
        s = dict(sd)
        if s["name"] == "head":
            s["src"] = parts_base + _V2_FACES.get(face, "head.png")
        slots.append(s)

    imgs = {}
    for s in slots:
        p = os.path.join(abs_base, os.path.basename(s["src"]))
        if os.path.isfile(p):
            try:
                imgs[s["src"]] = Image.open(p).convert("RGBA")
            except Exception:
                pass
    if not imgs.get(_V2_SLOTS[0]["src"]) and not any("body.png" in k for k in imgs):
        return None

    stage_w, stage_h = 512, 640
    scale = min(out_w / stage_w, out_h / stage_h)
    disp_w, disp_h = int(stage_w * scale), int(stage_h * scale)
    tmpdir = tempfile.mkdtemp(prefix="bonev2_", dir=_sr.RENDER_OUT)
    nframes = max(1, int(round(dur * fps)))
    base_xy = {b["name"]: (b.get("x", 0), b.get("y", 0)) for b in _V2_BONES}
    try:
        for fi in range(nframes):
            if fi % 15 == 0:
                try:
                    import sys as _sys
                    _sys.stderr.write("BONEV2_PROGRESS %d/%d\n" % (fi, nframes))
                    _sys.stderr.flush()
                except Exception:
                    pass
            t = fi / fps
            st = _v2_eval_st(act, t)
            if rig.get("tracks"):
                st = _v2_eval_st({"mode": "dynamic", "duration": loop_dur or dur, "loop": bool(loop_dur), "tracks": tracks}, t)
            for bd in _V2_BONES:
                b = bones_map[bd["name"]]
                b["rotation"] = 0
                b["x"], b["y"] = base_xy[bd["name"]]
            for pname, pv in st.items():
                b = bones_map.get(pname)
                if not b:
                    continue
                if "rotation" in pv:
                    b["rotation"] = pv["rotation"]
                if "dy" in pv:
                    b["y"] = base_xy[pname][1] + pv["dy"]
                if "dx" in pv:
                    b["x"] = base_xy[pname][0] + pv["dx"]
            _v2_world(bones_map, order)
            cv = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
            for s in sorted(slots, key=lambda x: x["z"]):
                _v2_draw_slot(cv, s, bones_map, imgs)
            cv = cv.resize((disp_w, disp_h), Image.BILINEAR)
            out_cv = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            out_cv.alpha_composite(cv, ((out_w - disp_w) // 2, (out_h - disp_h) // 2))
            out_cv.save(os.path.join(tmpdir, "f_%05d.png" % fi))
            if fi % 20 == 0:
                try:
                    import gc as _gc
                    _gc.collect()
                except Exception:
                    pass
        return tmpdir
    except Exception as e:
        try:
            import sys as _sys
            _sys.stderr.write("BONEV2_DIR_ERR %r\n" % (e,))
            _sys.stderr.flush()
        except Exception:
            pass
        return None


def render_bone_v2_frames(rig, dur, out_w, out_h, fps=20):
    """逐帧渲染骨骼 V2 角色 → 透明 webm（封装 render_bone_v2_frames_dir）。失败返回 None。"""
    tmpdir = render_bone_v2_frames_dir(rig, dur, out_w, out_h, fps)
    if not tmpdir:
        return None
    try:
        from features import shadiao_render as _sr
    except Exception:
        import shadiao_render as _sr
    webm = os.path.join(tmpdir, "bone_v2.webm")
    r = subprocess.run([_sr.FFMPEG, "-y", "-framerate", str(fps), "-i", os.path.join(tmpdir, "f_%05d.png"),
                        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30", webm],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not os.path.isfile(webm):
        return None
    return webm
