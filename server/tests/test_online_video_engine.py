# -*- coding: utf-8 -*-
"""在线视频引擎路由单元测试（resolve_engine / 缺配置诚实报错）。

覆盖「分镜编排页用在线模型生成视频」的引擎判定与失败诚实性：
  - resolve_engine 判定在线/本地/自动/缺省；
  - 未配置 video.online 时诚实返回 fail，绝不静默降级本地（REDUN-01/诚实原则）。
"""
import io
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

_SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVER_ROOT not in sys.path:
    sys.path.insert(0, _SERVER_ROOT)

import online_video_gen as ovg  # noqa: E402


class TestResolveEngine(unittest.TestCase):

    def test_explicit_online(self):
        self.assertEqual(ovg.resolve_engine({"engine": "online"}), "online")

    def test_explicit_local(self):
        self.assertEqual(ovg.resolve_engine({"engine": "local"}), "local")

    def test_auto_hits_online_model(self):
        self.assertEqual(
            ovg.resolve_engine({"engine": "auto", "model_id": "seedance-2.0-mini"}),
            "online")

    def test_auto_misses_online_model(self):
        self.assertEqual(
            ovg.resolve_engine({"engine": "auto", "model_id": "sd1.5"}),
            "local")

    def test_default_is_local(self):
        self.assertEqual(ovg.resolve_engine({}), "local")
        self.assertEqual(ovg.resolve_engine(None), "local")


class TestHonestFail(unittest.TestCase):

    @mock.patch("online_video_gen.get_video_online_config",
                return_value={"baseUrl": "", "apiKey": "", "model": ""})
    def test_missing_config_returns_fail(self, _m):
        # 未配置 video.online 时诚实返回 fail，不静默降级本地（也不发网络请求）
        level, note, _tail = ovg.generate_segment_video_online(
            {"scene_description": "测试场景"}, [], {},
            "D:/AI/manju_agent/.tmp/out.mp4",
            params={"engine": "online"}, emitter=None)
        self.assertEqual(level, "fail")
        self.assertIn("未配置", note)


class TestModelListParsing(unittest.TestCase):
    """模型列表拉取：修好解析后用户才能在下拉框选到账号真实可用的模型。"""

    @mock.patch("online_video_gen._http_json",
                return_value={"data": [{"id": "doubao-seedance-1-0-pro-fast-251015"}]})
    def test_parses_when_http_json_returns_dict(self, _m):
        """_http_json 内部已 json.loads 返回 dict；再 json.loads(dict) 会抛
        'the JSON object must be str, bytes or bytearray, not dict'，
        导致列表恒失败、只能退回硬编码兜底（用户因此选到已退役模型）。

        mock 用方舟真实视频 model_id（fast-251015）验证 dict 解析链路。
        """
        res = ovg.get_online_video_models(
            "volcano", "https://ark.cn-beijing.volces.com/api/v3", "sk-test")
        self.assertEqual(res["source"], "remote")
        self.assertEqual(res["models"], ["doubao-seedance-1-0-pro-fast-251015"])

    @mock.patch("online_video_gen._http_json", return_value={"data": [{"id": "m1"}]})
    def test_models_url_strips_task_endpoint_suffix(self, mock_http):
        """API 地址填完整任务端点时，须回退到 /api/v3 再拼 /models，
        否则请求 .../generations/tasks/models → 404。"""
        ovg.get_online_video_models(
            "volcano",
            "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks",
            "sk-test")
        called_url = mock_http.call_args[0][1]
        self.assertEqual(called_url, "https://ark.cn-beijing.volces.com/api/v3/models")


class TestModelAliasActivated(unittest.TestCase):
    """别名/兜底必须指向账号已开通的模型：方舟对未开通模型返回
    ModelNotOpen(404)，用户表现为「点生成视频立刻报错」。"""

    def test_alias_maps_to_real_model(self):
        # 别名表必须指向方舟真实存在的 model_id（不是前端抽象名），否则选了 404
        for alias, real in ovg._VIDEO_MODEL_ALIAS.items():
            self.assertTrue(
                real.startswith("doubao-seedance") or real.startswith("seedance"),
                "别名 %s 指向非方舟真实 model_id: %s" % (alias, real))

    def test_first_fallback_is_activated_model(self):
        self.assertEqual(ovg._ONLINE_VIDEO_MODEL_FALLBACKS["volcano"][0],
                         "doubao-seedance-1-0-pro-fast-251015")
        # doubao-seedance-1-5-pro-251215 在方舟已转 Retiring，不得再作首选兜底
        self.assertNotIn("doubao-seedance-1-5-pro-251215",
                         ovg._ONLINE_VIDEO_MODEL_FALLBACKS["volcano"])


class TestVolcanoPayloadHonorsUserChoices(unittest.TestCase):
    """payload 必须反映用户在界面上选的时长/比例/音频，不能恒用默认值。"""

    def test_duration_ratio_audio_from_params(self):
        body = ovg._build_volcano_payload(
            "doubao-seedance-1-0-pro-fast-251015", "prompt", "1280x720", 12, 0,
            ratio="9:16", generate_audio=True)
        self.assertEqual(body["duration"], 12)
        self.assertEqual(body["ratio"], "9:16")
        self.assertTrue(body["generate_audio"])

    def test_defaults_when_not_provided(self):
        body = ovg._build_volcano_payload("m", "p", "1280x720", None, 0)
        self.assertEqual(body["duration"], 5)
        self.assertEqual(body["ratio"], "16:9")
        self.assertFalse(body["generate_audio"])


class TestSubmitErrorDetail(unittest.TestCase):
    """提交失败必须把方舟返回的真实原因带给用户。

    旧实现先 _log 读一次 body、再拼错误消息读一次，而 HTTPError 的 body 是
    一次性 stream → 第二次读到空串，用户只看到「HTTP 404：」后面什么都没有，
    无法判断是模型未开通还是配置错误。
    """

    def _mk_err(self, code, body):
        return urllib.error.HTTPError("http://x", code, "err", {},
                                      io.BytesIO(body.encode("utf-8")))

    @mock.patch("online_video_gen.get_video_online_config",
                return_value={"baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
                              "apiKey": "k", "model": "m", "provider": "volcano"})
    def test_model_not_open_is_reported(self, _cfg):
        body = ('{"error":{"code":"ModelNotOpen","message":"Your account has not '
                'activated the model doubao-seedance-2-0-260128."}}')
        with mock.patch("online_video_gen._http_json", side_effect=self._mk_err(404, body)):
            level, note, _ = ovg.generate_segment_video_online(
                {"scene_description": "s"}, [], {}, "D:/AI/manju_agent/.tmp/o.mp4",
                params={"engine": "online", "model_id": "doubao-seedance-2-0-260128"},
                emitter=None)
        self.assertEqual(level, "fail")
        self.assertIn("ModelNotOpen", note)   # 方舟原文必须透传
        self.assertIn("未开通", note)          # 并给出可行动的中文提示

    @mock.patch("online_video_gen.get_video_online_config",
                return_value={"baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
                              "apiKey": "k", "model": "m", "provider": "volcano"})
    def test_generic_http_error_keeps_body(self, _cfg):
        body = '{"error":{"code":"InvalidParameter","message":"bad duration"}}'
        with mock.patch("online_video_gen._http_json", side_effect=self._mk_err(400, body)):
            level, note, _ = ovg.generate_segment_video_online(
                {"scene_description": "s"}, [], {}, "D:/AI/manju_agent/.tmp/o.mp4",
                params={"engine": "online", "model_id": "m"}, emitter=None)
        self.assertEqual(level, "fail")
        self.assertIn("bad duration", note)


class TestAssetInjection(unittest.TestCase):
    """在线视频必须注入资产参考图，否则「生成的视频与上传资产无关」。

    根因：generate_segment_video_online 收了 asset_refs 却从未使用，payload 只有
    text content；而本地 ComfyUI 分支有 IP-Adapter（角色）/ ControlNet（场景）注入。
    """

    def _mk_png(self):
        fd, path = tempfile.mkstemp(suffix=".png", dir=os.path.join(_SERVER_ROOT, ".tmp"))
        os.close(fd)
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        return path

    def test_text_only_without_image(self):
        body = ovg._build_volcano_payload("m", "p", "1280x720", 5, 0)
        self.assertEqual([c["type"] for c in body["content"]], ["text"])

    def test_image_url_appended_with_image_path(self):
        path = self._mk_png()
        try:
            body = ovg._build_volcano_payload("m", "p", "1280x720", 5, 0, image_path=path)
        finally:
            os.remove(path)
        self.assertEqual([c["type"] for c in body["content"]], ["text", "image_url"])
        self.assertTrue(body["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_first_frame_has_priority(self):
        path = self._mk_png()
        try:
            _got, src, _note = ovg._resolve_first_frame([], {"first_frame": path})
        finally:
            os.remove(path)
        self.assertEqual(src, "first_frame")

    @mock.patch("online_video_gen._collect_asset_images",
                return_value=("/tmp/role.png", "/tmp/scene.png", None))
    def test_role_preferred_over_scene(self, _m):
        got, src, _note = ovg._resolve_first_frame([{"asset_id": "a1"}], {})
        self.assertEqual(got, "/tmp/role.png")
        self.assertEqual(src, "role")


if __name__ == "__main__":
    unittest.main()