# -*- coding: utf-8 -*-
"""验收测试：在线图生图（img2img）请求体构造正确 + 不支持平台诚实降级。

机器判定：assert 断言 + pytest 非零退出码，覆盖：
  - 火山 Seedream：body 含 generate_type=image2image + image + strength
  - 硅基流动 FLUX：body 含 image 字段
  - 阿里通义万相：端点改为 image2image + input.image
  - OpenAI 原生（无 apiBase）：返回「不支持图生图」错误（诚实降级，不假装）
  - 腾讯混元：返回「暂不支持」错误（诚实降级）
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import online_img_gen as oig
from unittest import mock
import pytest


@pytest.fixture
def capture():
    """捕获 _http_post_json 的 url + body，并按端点回一个合法响应。"""
    class Cap:
        def __init__(self):
            self.url = None
            self.body = None
            self.calls = 0
        def fake(self, url, data, timeout, headers=None, **kw):
            self.calls += 1
            self.url = url
            self.body = json.loads(data.decode("utf-8"))
            # 阿里异步创建任务接口返回 task_id；其余（OpenAI 兼容）返回 images
            if "image2image" in url or "text2image" in url:
                return json.dumps({"output": {"task_id": "t1"}}).encode("utf-8")
            return json.dumps({"data": [{"url": "http://example.com/img.png"}]}).encode("utf-8")
    return Cap()


def test_volcano_img2img(capture):
    """火山 Seedream 图生图：官方规范为「带 image 字段」，无 generate_type / strength。

    2026-09-17 修正：旧实现额外下发 generate_type=image2image 与 strength，
    但官方《图片生成（Seedream 系列模型）》参数表只有 image（URL / data:image 前缀 base64），
    多发的字段属平台不认识的非法参数，是图生图失败的隐患，故移除并在此断言「不再发」。
    """
    with mock.patch.object(oig, "_http_post_json", capture.fake):
        res, err = oig.online_generate_image({
            "provider": "volcano", "apiKey": "x", "model": "doubao-seedream-4-5-251128",
            "prompt": "p", "image": "data:image/png;base64,AAAA", "extra": {"strength": 0.5},
        })
    assert err is None, "火山 img2img 不应报错: %s" % err
    assert capture.body.get("image") == "data:image/png;base64,AAAA", "火山 img2img 需透传 image"
    assert "generate_type" not in capture.body, "官方无 generate_type 参数，got %s" % capture.body
    assert "strength" not in capture.body, "官方无 strength 参数，got %s" % capture.body
    # 参考图要继续作下游图生图输入，默认不加「AI生成」水印
    assert capture.body.get("watermark") is False, "参考图生成需 watermark=False, got %s" % capture.body
    # seed / guidance_scale 仅 3.0 系列支持，4.5 下发会被拒
    assert "seed" not in capture.body, "doubao-seedream-4.5 不支持 seed, got %s" % capture.body
    assert "guidance_scale" not in capture.body, "doubao-seedream-4.5 不支持 guidance_scale, got %s" % capture.body


def test_volcano_3t2i_keeps_seed_and_guidance(capture):
    """3.0-t2i 是唯一支持 seed / guidance_scale 的 Seedream 模型，必须保留下发。"""
    with mock.patch.object(oig, "_http_post_json", capture.fake):
        res, err = oig.online_generate_image({
            "provider": "volcano", "apiKey": "x", "model": "doubao-seedream-3-0-t2i-250415",
            "prompt": "p", "seed": 123, "extra": {"guidance_scale": 3.5},
        })
    assert err is None, "3.0-t2i 不应报错: %s" % err
    assert capture.body.get("seed") == 123, "3.0-t2i 需保留 seed, got %s" % capture.body
    assert capture.body.get("guidance_scale") == 3.5, "3.0-t2i 需保留 guidance_scale, got %s" % capture.body


def test_siliconflow_img2img(capture):
    with mock.patch.object(oig, "_http_post_json", capture.fake):
        res, err = oig.online_generate_image({
            "provider": "siliconflow", "apiKey": "sk-x", "model": "black-forest-labs/FLUX.1-dev",
            "prompt": "p", "image": "data:image/png;base64,BBBB",
        })
    assert err is None, "硅基 img2img 不应报错: %s" % err
    assert capture.body.get("image") == "data:image/png;base64,BBBB", "硅基 img2img 需带 image 字段"
    assert "generate_type" not in capture.body, "硅基走通用 OpenAI 格式不应有 generate_type"


def test_dashscope_img2img(capture):
    poll = {"output": {"results": [{"url": "http://example.com/dash.png"}]}}
    with mock.patch.object(oig, "_http_post_json", capture.fake), \
         mock.patch.object(oig, "_dashscope_poll_task", return_value=poll):
        res, err = oig.online_generate_image({
            "provider": "dashscope", "apiKey": "sk-x", "model": "wanx-v1",
            "prompt": "p", "image": "data:image/png;base64,CCCC",
        })
    assert err is None, "阿里 img2img 不应报错: %s" % err
    assert "image2image" in capture.url, "阿里 img2img 端点应为 image2image, got %s" % capture.url
    assert capture.body["input"]["image"] == "data:image/png;base64,CCCC", "阿里 img2img 需 input.image"
    assert res and res.get("images") and res["images"][0]["url"] == "http://example.com/dash.png"


def test_openai_native_img2img_degraded():
    # OpenAI 原生 images/generations 不支持 image 输入，必须诚实降级
    res, err = oig.online_generate_image({
        "provider": "openai", "apiKey": "x", "model": "dall-e-3",
        "prompt": "p", "image": "data:image/png;base64,DDDD",
    })
    assert res is None, "OpenAI 原生 img2img 必须失败"
    assert err and "不支持图生图" in err.get("error", ""), "OpenAI 原生 img2img 应诚实降级, got %s" % err


def test_hunyuan_img2img_degraded():
    res, err = oig.online_generate_image({
        "provider": "hunyuan", "apiKey": "x", "apiBase": "https://hunyuan.example.com/v1/images/generations",
        "model": "hunyuan-image", "prompt": "p", "image": "data:image/png;base64,EEEE",
    })
    assert res is None, "腾讯混元 img2img 必须失败"
    assert err and "暂不支持" in err.get("error", ""), "腾讯混元 img2img 应诚实降级, got %s" % err


if __name__ == "__main__":
    import pytest as _pytest
    raise SystemExit(_pytest.main([__file__, "-v"]))
