#!/usr/bin/env python3
"""在线图像生成 Authorization 头传递测试。

复现/预防：硅基流动、火山引擎、OpenAI 兼容、阿里云百炼、腾讯混元
在调用 _http_post_json 时丢失 headers，导致 401 Unauthorized 的回归。
"""
import os
import sys
import json
import unittest
from unittest import mock

import urllib.error  # noqa: E402

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # manju_agent/server
sys.path.insert(0, _SERVER)

import online_img_gen as oig  # noqa: E402
from common import ok  # noqa: E402


class OnlineImgGenHeadersTest(unittest.TestCase):
    """验证所有在线平台都把鉴权头正确发出去。"""

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_siliconflow_sends_bearer_authorization(self, mock_urlopen):
        """硅基流动 OpenAI 兼容格式：必须带 Authorization: Bearer <apiKey>。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/sf.png"}]
        }).encode("utf-8")

        result, err = oig.online_generate_image({
            "provider": "siliconflow",
            "apiBase": "https://api.siliconflow.cn/v1/images/generations",
            "apiKey": "sk-siliconflow-test-key",
            "model": "Kwai-Kolors/Kolors",
            "prompt": "a cat on a windowsill",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err, "不应返回错误：%s" % err)
        self.assertEqual(len(mock_urlopen.call_args_list), 1)
        req = mock_urlopen.call_args[0][0]
        # urllib.request.Request.get_header 不区分大小写；自定义头在 unredirected_hdrs 中也能取到
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-siliconflow-test-key")
        self.assertEqual(req.get_header("Content-type"), "application/json")

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_sends_bearer_authorization(self, mock_urlopen):
        """火山引擎 OpenAI 兼容格式：同样必须带 Authorization。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/vol.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "sk-volcano-test-key",
            "model": "doubao-seedream",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-volcano-test-key")

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_strips_whitespace_in_api_key(self, mock_urlopen):
        """前端/配置里复制 key 时夹带首尾空格，后端应自动 trim，避免 401。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/vol.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "  ark-test-key-with-spaces  ",
            "model": "doubao-seedream",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer ark-test-key-with-spaces")

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_size_preset_used_over_wh(self, mock_urlopen):
        """火山支持 '2K' 预设尺寸，应优先于 width/height 换算作为 size 下发。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/vol.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "ark-test-key",
            "model": "doubao-seedream-5-0-pro-260628",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
            "extra": {"size_preset": "2K", "watermark": True},
        })

        self.assertIsNone(err)
        req = mock_urlopen.call_args[0][0]
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["size"], "2K")
        self.assertTrue(body["watermark"])

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_defaults_to_2k_when_no_preset(self, mock_urlopen):
        """火山未选预设时，默认使用 2K（该模型 1920x1080 等尺寸会触发 InvalidParameter）。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/vol.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "ark-test-key",
            "model": "doubao-seedream-5-0-pro-260628",
            "prompt": "a cat",
            "width": 1920, "height": 1080, "count": 1,
        })

        self.assertIsNone(err)
        body = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(body["size"], "2K")
        self.assertNotIn("watermark", body)

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_siliconflow_still_uses_wh_when_no_preset(self, mock_urlopen):
        """非火山平台未选预设时仍按 WxH 下发 size。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/sf.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "siliconflow",
            "apiKey": "sk-siliconflow-test-key",
            "apiBase": "https://api.siliconflow.cn/v1",
            "model": "black-forest-labs/FLUX.1-schnell",
            "prompt": "a cat",
            "width": 1280, "height": 720, "count": 1,
        })

        self.assertIsNone(err)
        body = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(body["size"], "1280x720")
        self.assertNotIn("sequential_image_generation", body)

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_adds_seedream_specific_fields(self, mock_urlopen):
        """火山方舟 Seedream 需要 sequential_image_generation 与 stream 字段（与可用 curl 一致）。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/vol.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "ark-test-key",
            "model": "doubao-seedream-5-0-260128",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        body = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
        self.assertEqual(body["sequential_image_generation"], "disabled")
        self.assertFalse(body["stream"])

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_openai_compatible_sends_bearer_authorization(self, mock_urlopen):
        """通用 OpenAI 兼容：apiBase 兜底 provider 默认 openai，必须带 Authorization。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/openai.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "openai",
            "apiBase": "https://my-openai-proxy.example.com/v1/images/generations",
            "apiKey": "sk-openai-test-key",
            "model": "dall-e-3",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-openai-test-key")

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_dashscope_sends_authorization_and_async_header(self, mock_urlopen):
        """阿里云百炼：提交任务时必须同时携带 Authorization 与 X-DashScope-Async。"""
        def _side_effect(req, timeout=None):
            # 第一次：提交异步任务，返回 task_id；第二次及以后：任务完成，停止轮询
            if isinstance(req, str):
                url = req
            else:
                url = req.get_full_url()
            if "tasks/" in url:
                return mock.MagicMock(__enter__=lambda *a: mock.MagicMock(
                    read=lambda: json.dumps({"output": {"task_status": "SUCCEEDED",
                                                        "results": [{"url": "https://example.com/ds.png"}]}}).encode()))
            return mock.MagicMock(__enter__=lambda *a: mock.MagicMock(
                read=lambda: json.dumps({"output": {"task_id": "t-123"}}).encode()))

        mock_urlopen.side_effect = _side_effect

        _, err = oig.online_generate_image({
            "provider": "dashscope",
            "apiKey": "sk-dashscope-test-key",
            "model": "wanx-v1",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        first_req = mock_urlopen.call_args_list[0][0][0]
        self.assertEqual(first_req.get_header("Authorization"), "Bearer sk-dashscope-test-key")
        self.assertEqual(first_req.headers.get("X-dashscope-async"), "enable")

    def test_ok_accepts_code_kwarg(self):
        """生成接口以 ok({...}, code=400/500) 返回错误，ok() 必须支持 code 参数，
        否则会抛 'ok() got an unexpected keyword argument code' 把火山真实错误吞成 500。"""
        self.assertEqual(ok({"error": "未配置API Key"}, code=400)["code"], 400)
        self.assertEqual(ok({"error": "x"}, code=500)["code"], 500)
        self.assertEqual(ok({"hello": "world"})["code"], 0)

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_hunyuan_sends_bearer_authorization(self, mock_urlopen):
        """腾讯混元：必须携带 Authorization。"""
        mock_urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "data": [{"url": "https://example.com/hy.png"}]
        }).encode("utf-8")

        _, err = oig.online_generate_image({
            "provider": "hunyuan",
            "apiKey": "sk-hunyuan-test-key",
            "model": "hunyuan-image",
            "prompt": "a cat",
            "width": 64, "height": 64, "count": 1,
        })

        self.assertIsNone(err)
        req = mock_urlopen.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer sk-hunyuan-test-key")


class OnlineImgGenErrorSurfacingTest(unittest.TestCase):
    """验证火山等平台返回的 HTTP 错误体（含具体原因）能透传到前端，不再被截断成 'HTTP Error 429'。"""

    def _http_error(self, code, body):
        e = urllib.error.HTTPError(
            url="https://ark.cn-beijing.volces.com/api/v3/images/generations",
            code=code, msg="", hdrs=None, fp=None,
        )
        e.read = lambda: body.encode("utf-8")
        return e

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_429_surfaces_safe_experience_mode(self, mock_urlopen):
        """火山 429（安全体验模式额度耗尽）：错误信息必须包含 SetLimitExceeded 与可操作提示。"""
        body = json.dumps({
            "error": {
                "code": "SetLimitExceeded",
                "message": "Your account has reached the set inference limit for the "
                           "[doubao-seedream-5-0-pro] model, and the model service has been paused. "
                           'please visit the Model Activation page to adjust or close the '
                           '"Safe Experience Mode".',
            }
        })
        mock_urlopen.side_effect = self._http_error(429, body)

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "sk-volcano-test-key",
            "model": "doubao-seedream-5-0-pro-260628",
            "prompt": "a cat",
            "width": 1024, "height": 1024, "count": 1,
        })

        self.assertIsNotNone(err)
        self.assertIn("SetLimitExceeded", err["error"])
        self.assertIn("安全体验模式", err["error"])
        self.assertIn("模型激活", err["error"])

    @mock.patch("online_img_gen.urllib.request.urlopen")
    def test_volcano_400_surfaces_provider_message(self, mock_urlopen):
        """火山 400：应透传平台返回的错误原文，而不是笼统的 HTTP 错误。"""
        body = json.dumps({"error": {"code": "InvalidParameter", "message": "size invalid"}})
        mock_urlopen.side_effect = self._http_error(400, body)

        _, err = oig.online_generate_image({
            "provider": "volcano",
            "apiKey": "sk-volcano-test-key",
            "model": "doubao-seedream-5-0-pro-260628",
            "prompt": "a cat",
            "width": 1024, "height": 1024, "count": 1,
        })

        self.assertIsNotNone(err)
        self.assertIn("size invalid", err["error"])


if __name__ == "__main__":
    unittest.main()
