# -*- coding: utf-8 -*-
"""视频生成就绪状态诊断（机器判定，unittest）。

背景：短剧「分镜生视频」链路历史报错「在线模型调用失败：未配置在线模型名」。
本测试把该链路的四个独立判据固化为断言，运行即得当前环境是否可生成视频的机器判定：

  R1 引擎分流     —— 前端 useProject.js 默认 engine='local'；resolve_engine 的判定规则。
                    （纯逻辑，恒为绿）
  R2 在线视频配置 —— video.online 是否完整（baseUrl/apiKey/model）。若走「在线」分支必须齐全。
  R3 提示词 LLM   —— create 域 LLM 的 model 是否已配。「未配置在线模型名」的根因判据。
  R4 本地算力     —— ComfyUI(:8188) / Ollama(:11434) 是否在线。本地分支出图/翻译的必要前提。

运行（在项目根）：
    .\\server\\.venv\\Scripts\\python.exe server/tests/test_video_generation_readiness.py

判定语义：
    本地引擎（默认 engine=local）可生成视频  ⇔ R1 通过 + R3 通过 + R4(ComfyUI) 通过。
    在线引擎（engine=online）可生成视频      ⇔ R1 通过 + R2 通过。
"""
import os
import sys
import json
import socket
import unittest

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

import db
import online_video_gen


def _get_model_settings():
    conn = db.get_conn()
    try:
        row = db.fetch_one(conn, "SELECT value FROM settings WHERE key=?", ("modelSettings",))
        if row and row.get("value"):
            try:
                return json.loads(row["value"])
            except Exception:
                return {}
        return {}
    finally:
        conn.close()


def _port_open(host, port, timeout=1.2):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        s.close()


class VideoGenerationReadinessTest(unittest.TestCase):
    """四项独立判定。R1/R3 为逻辑/配置断言；R2/R4 为当前环境就绪断言。"""

    def test_r1_engine_routing(self):
        """前端默认 engine='local'，缺省亦回退本地；仅显式 online 走在线。"""
        self.assertEqual(online_video_gen.resolve_engine({"engine": "local"}), "local")
        self.assertEqual(online_video_gen.resolve_engine({}), "local")
        self.assertEqual(online_video_gen.resolve_engine({"engine": "auto",
                                                          "model_id": "not-online-x"}), "local")
        self.assertEqual(online_video_gen.resolve_engine({"engine": "online"}), "online")
        self.assertEqual(online_video_gen.resolve_engine({"engine": "auto",
                                                          "model_id": "seedance-2.0-mini"}), "online")

    def test_r2_video_online_config(self):
        """在线视频分支依赖 video.online（baseUrl/apiKey/model）齐全。"""
        cfg = online_video_gen.get_video_online_config()
        missing = [k for k in ("baseUrl", "apiKey", "model") if not cfg.get(k)]
        print("\n[R2] video.online = %r  missing=%r" % (cfg, missing))
        self.assertFalse(
            missing,
            "在线视频引擎不可用：video.online 缺失 %s。"
            "如需「在线视频」，请到 设置→模型配置→视频 填写在线 API；"
            "否则保持默认本地引擎（当前默认 engine='local'，不受此影响）。" % missing)

    def test_r3_prompt_llm_configured(self):
        """本地分支英文提示词走 create 域 LLM；model 为空即历史「未配置在线模型名」根因。"""
        ms = _get_model_settings()
        create = ms.get("create", {}) if isinstance(ms, dict) else {}
        provider = create.get("provider", "")
        if provider == "online":
            model = ((create.get("online") or {}).get("model") or "").strip()
        else:
            model = ((create.get("local") or {}).get("model") or "").strip()
        print("\n[R3] create.provider=%r  model=%r" % (provider, model))
        self.assertTrue(
            model,
            "create 域 LLM model 为空 → 英文提示词会抛「未配置在线模型名」。")

    def test_r4_local_backend_reachable(self):
        """本地分支出图依赖 ComfyUI(:8188)；本地翻译依赖 Ollama(:11434)。"""
        comfy = _port_open("127.0.0.1", 8188)
        ollama = _port_open("127.0.0.1", 11434)
        print("\n[R4] ComfyUI(8188)=%s  Ollama(11434)=%s" % (comfy, ollama))
        self.assertTrue(
            comfy,
            "本地视频引擎不可用：ComfyUI(:8188) 未启动。"
            "请启动 ComfyUI（--force-fp32，480p 可稳定运行）后重试。")


if __name__ == "__main__":
    unittest.main(verbosity=2)