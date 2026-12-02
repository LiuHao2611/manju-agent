# -*- coding: utf-8 -*-
"""历史记录网格缩略图（server/main.py ?thumb=<size>）的正式回归用例（2026-09-26）。

背景：用户反馈 txt2img 页「历史记录」打开慢、网格空白一片。量化后确认网格
<img src> 直指磁盘原图：单张 avg 5.2MB（max 9.2MB），一页 40 张 = 201.6MB，
浏览器并发只有 6 条、每张还要解码 —— 这就是空格子的根因。

修法：/file 增加 `?thumb=512`，Pillow 生成 WebP 落盘 outputs/thumbs/，
网格改走缩略图（实测 0.79MB/页，约 255 倍）；点开大图预览仍走原图。

本文件锁定三条底线：
  1) 正确性：缩略图必须是**合法的 WebP**（Content-Type=image/webp）。
     踩坑记录：缩略图文件名若沿用原图后缀（512_x.png），FastAPI 按扩展名猜
     MIME 会回 image/png，浏览器可能用 PNG 解码器解 WebP → 图直接挂掉。
     所以 thumbnail_path() 强制 `.webp` 后缀。
  2) 安全性：只允许白名单尺寸，任何异常一律降级回原图，绝不能让图片打不开；
     且降级路径不得静默吞异常（CLOSE-02）。
  3) 收益：一页历史缩略图传输总量必须显著小于原图总量（防复发）。

只读约束：不发任何生成请求、不调用任何模型、不改 DB。集成段只读 :7788 的
真实验证，服务未启动时明确 skip（不是静默通过）。
"""
import os
import sys
import time
import shutil
import tempfile
import urllib.request

import pytest

_SERVER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "server")
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

import main  # noqa: E402  import 后才有 main.THUMB_DIR 等模块级常量（uvicorn 启动在 __main__ 守卫内，导入无副作用）

API = "http://127.0.0.1:7788/api/v1"
ROOT = "http://127.0.0.1:7788"
PAGE_SIZE = 40
# 一页 40 张缩略图实测 0.79MB；原图 201.6MB。5MB 阈值留 6 倍余量抗抖动。
PAGE_THUMB_LIMIT_BYTES = 5 * 1024 * 1024
# 单张缩略图相对原图的压缩比下限（实测 30KB vs 8992KB，余量宽松）
THUMB_RATIO = 20.0


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
@pytest.fixture
def thumb_dir():
    """把 main.THUMB_DIR 指到临时目录，测完还原；避免污染真实 outputs/thumbs。"""
    real = main.THUMB_DIR
    tmp = tempfile.mkdtemp(prefix="manju_thumb_test_")
    main.THUMB_DIR = os.path.join(tmp, "thumbs")
    try:
        yield main.THUMB_DIR
    finally:
        main.THUMB_DIR = real
        shutil.rmtree(tmp, ignore_errors=True)


def _make_src_image(size=(1600, 1200)):
    """合成一张可编码的 RGB PNG 源图（纯 Pillow，不触碰任何模型）。"""
    from PIL import Image
    tmp = tempfile.mkdtemp(prefix="manju_thumb_src_")
    p = os.path.join(tmp, "sample_00001_.png")
    im = Image.new("RGB", size, (200, 120, 60))
    for x in range(0, size[0], 40):          # 加纹理，避免纯色导致压缩比失真
        for y in range(0, size[1], 40):
            im.paste((30, 90, 180), (x, y, min(x + 20, size[0]), min(y + 20, size[1])))
    im.save(p, format="PNG")
    return p


def _http_get(url, timeout=60):
    """无代理直连（环境有 HTTP_PROXY，不 bypass 会让请求被拒固定 ~2s）。

    返回 headers 统一转小写键：EmailMessage 的大小写取决于服务端，直接
    h.get('Content-Type') 会拿到 None 而误判成「没走缩略图」。
    """
    def _lower(hdrs):
        return {k.lower(): v for k, v in hdrs.items()}

    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url)
    try:
        with op.open(req, timeout=timeout) as r:
            return r.status, _lower(r.headers), r.read()
    except urllib.error.HTTPError as e:       # 保留 headers（既有 CT 也有 content-length）
        return e.code, _lower(e.headers), e.read()


def _http_get_soft(url, timeout=15):
    """同 _http_get，但连接类异常（web_app 是 HTTP/1.0 且直接关连接）转成 (None, {}, b'')。

    用于「服务端还在不在」不重要、只在乎响应内容对不对的断言，避免被 HTTP/1.0 特性带偏。
    """
    try:
        return _http_get(url, timeout=timeout)
    except Exception:
        return None, {}, b""


def _server_alive():
    try:
        _http_get(ROOT + "/metrics", timeout=5)
        return True
    except Exception:
        return False


def _history_images(limit=PAGE_SIZE):
    """从 :7788 取历史列表里的图片 url（只读）。服务不可用抛 pytest.skip。"""
    if not _server_alive():
        pytest.skip("backend :7788 未启动，跳过集成用例（不是静默通过）")
    import json
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(urllib.request.Request(
            API + "/t2i/tasks?type=t2i_local&size=%d" % limit), timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    rows = (data.get("data") or {}).get("items") or (data.get("data") or [])
    return [i["url"] for x in rows for i in (x.get("images") or []) if i.get("url")]


# ---------------------------------------------------------------------------
# 1) thumbnail_path：命名与后缀（Content-Type 正确性的前提）
# ---------------------------------------------------------------------------
def test_thumbnail_path_uses_webp_suffix(thumb_dir):
    p = main.thumbnail_path("/outputs/ComfyUI_00001_.png", 512)
    assert p.endswith(".webp"), "缩略图后缀必须是 .webp，否则 FastAPI 按原图扩展名猜 MIME"
    assert os.path.basename(p).startswith("512_")
    assert "ComfyUI_00001_" in os.path.basename(p)


def test_thumbnail_path_strips_source_extension(thumb_dir):
    p = main.thumbnail_path("/outputs/a.b.c.jpeg", 256)
    assert os.path.basename(p) == "256_a.b.c.webp"


def test_thumbnail_path_sizes_are_independent(thumb_dir):
    paths = {s: main.thumbnail_path("/outputs/x.png", s) for s in main.THUMB_SIZES}
    assert len(paths) == len(main.THUMB_SIZES), "不同尺寸必须落不同文件，否则会互相覆盖"


# ---------------------------------------------------------------------------
# 2) build_thumbnail：合法 WebP / 幂等 / 无 .part 残留 / 异常降级
# ---------------------------------------------------------------------------
def test_build_thumbnail_produces_valid_webp(thumb_dir):
    from PIL import Image
    src = _make_src_image()
    out = main.build_thumbnail(src, 512)
    assert out and os.path.isfile(out)
    with Image.open(out) as im:
        assert im.format == "WEBP", "内容必须是真 WebP，不能只是后缀叫 webp"
        assert max(im.size) <= 512, "缩略图最大边不得超过请求尺寸，原图 %s" % (im.size,)


def test_build_thumbnail_idempotent(thumb_dir):
    from PIL import Image
    src = _make_src_image()
    first = main.build_thumbnail(src, 512)
    m1 = os.path.getmtime(first)
    time.sleep(0.05)
    second = main.build_thumbnail(src, 512)
    assert second == first and os.path.getmtime(second) >= m1, "重复生成应命中同一路径"
    with Image.open(second) as im:
        assert im.size == Image.open(first).size


def test_build_thumbnail_leaves_no_part_file(thumb_dir):
    src = _make_src_image()
    out = main.build_thumbnail(src, 256)
    assert os.path.isfile(out)
    leftovers = [f for f in os.listdir(thumb_dir) if f.endswith(".part")]
    assert leftovers == [], "成功路径不得残留 .part，否则磁盘会堆积半成品: %s" % leftovers


@pytest.mark.parametrize("bad_name", ["not_an_image.txt", "broken.png"])
def test_build_thumbnail_invalid_source_returns_none(thumb_dir, bad_name):
    """降级语义：任何异常都必须返回 None 而不是抛出去，且不留 .part。"""
    tmp = tempfile.mkdtemp(prefix="manju_bad_")
    p = os.path.join(tmp, bad_name)
    with open(p, "w", encoding="utf-8") as f:
        f.write("this is definitely not a png")
    assert main.build_thumbnail(p, 512) is None, "不可解码的源图必须降级回原图"
    assert [f for f in os.listdir(thumb_dir) if f.endswith(".part")] == []


def test_build_thumbnail_missing_source_returns_none(thumb_dir):
    assert main.build_thumbnail(os.path.join(thumb_dir, "nope.png"), 512) is None


# ---------------------------------------------------------------------------
# 3) purge_thumbnails：OPS-02 声明的 TTL 清理者（幂等 / 分批 / 不误删）
# ---------------------------------------------------------------------------
def test_purge_thumbnails_ttl_boundary(thumb_dir):
    src = _make_src_image()
    fresh = main.build_thumbnail(src, 512)
    assert os.path.isfile(fresh)
    # 未过期 → 不删
    assert main.purge_thumbnails(older_than_days=30) == 0
    assert os.path.isfile(fresh)
    # 伪造为过期 → 删
    old = time.time() - 31 * 86400
    os.utime(fresh, (old, old))
    assert main.purge_thumbnails(older_than_days=30) == 1
    assert not os.path.isfile(fresh)


def test_purge_thumbnails_is_idempotent(thumb_dir):
    main.build_thumbnail(_make_src_image(), 512)
    assert main.purge_thumbnails(older_than_days=0) == 1
    assert main.purge_thumbnails(older_than_days=0) == 0, "清理必须幂等，重复调用不得报错"


def test_purge_thumbnails_respects_batch_cap(thumb_dir):
    src = _make_src_image()
    for s in main.THUMB_SIZES:
        main.build_thumbnail(src, s)
    for f in os.listdir(thumb_dir):          # 全部标记为过期
        old = time.time() - 60 * 86400
        os.utime(os.path.join(thumb_dir, f), (old, old))
    assert main.purge_thumbnails(older_than_days=30, batch=2) == 2, "批大小必须可限制（OPS-03 ≤500）"


def test_purge_thumbnails_missing_dir_returns_zero(thumb_dir):
    assert main.purge_thumbnails(older_than_days=0) == 0


# ---------------------------------------------------------------------------
# 4) 集成：/file?thumb= —— 服务未启动时 skip，绝不静默通过
# ---------------------------------------------------------------------------
def test_file_thumb_serves_webp_and_smaller():
    urls = _history_images(1)
    if not urls:
        pytest.skip("历史里没有可用图片 url")
    u = urls[0]
    sep = "&" if "?" in u else "?"
    _, hf, _ = _http_get(ROOT + u)
    _, ht, body = _http_get(ROOT + u + sep + "thumb=512")
    assert ht.get("content-type") == "image/webp", "网格拿到非 WebP → 浏览器可能渲染失败"
    assert body and int(ht.get("content-length", 0)) > 0
    if int(hf.get("Content-Length", 0)) > 0:
        ratio = int(hf.get("content-length")) / int(ht.get("content-length", 1))
        assert ratio >= THUMB_RATIO, "压缩比不足：原图 %s vs 缩略 %s" % (
            hf.get("content-length"), ht.get("content-length"))


def test_file_without_thumb_still_serves_original():
    """无创性底线：不带 thumb 的调用行为必须完全不变（预览弹窗/参考图仍走原图）。"""
    urls = _history_images(1)
    if not urls:
        pytest.skip("历史里没有可用图片 url")
    code, h, _ = _http_get(ROOT + urls[0])
    assert code == 200
    assert h.get("content-type") != "image/webp", "不带 thumb 时不得被缩略图逻辑劫持"


def test_file_thumb_out_of_whitelist_falls_back():
    urls = _history_images(1)
    if not urls:
        pytest.skip("历史里没有可用图片 url")
    u = urls[0] + ("&" if "?" in urls[0] else "?") + "thumb=9999"
    code, h, _ = _http_get(ROOT + u)
    assert code == 200
    assert h.get("content-type") != "image/webp", "白名单外尺寸必须降级回原图"


def test_thumb_build_does_not_block_event_loop():
    """ Regression（2026-09-26）：build_thumbnail 是 CPU 密集的 Pillow 同步编码。

    曾直接在 async def serve_file 里同步调用 → **阻塞整个事件循环**：首次进页面
    40 张并发生成时，列表接口/其它请求全部排队（用户感知「一卡一卡」）。
    修法：`await asyncio.to_thread(build_thumbnail, ...)`。

    本用例删掉若干缩略图后，并发请求它们，同时在另一侧轮询列表接口：
    若事件循环被阻塞，列表延迟会飙升到秒级。
    """
    urls = _history_images(4)
    if len(urls) < 4:
        pytest.skip("历史图片不足 4 张，无法构造并发生成场景")

    # 强制走「mtime 过期 → 重新生成」路径。
    # 刻意**不删除**缓存文件（删真实产物会被拦截，且没必要）：
    # serve_file 的缓存判定是 `mtime(thumb) >= mtime(src)`，把缩略图 mtime 改旧即可。
    # 原图不一定都在 OUTPUTS 下（可能在 ComfyUI 输出目录），取不到就跳过本用例。
    expired = 0
    for u in urls:
        fname = os.path.basename(u.split("name=")[-1].split("&")[0])
        src = os.path.join(main.OUTPUTS, fname)
        tp = main.thumbnail_path(src, 512)
        if not (os.path.isfile(src) and os.path.isfile(tp)):
            continue
        old = time.time() - 60
        os.utime(tp, (old, old))
        expired += 1
    if expired == 0:
        pytest.skip("样本图不在 %s 下或缓存未生成（可能在 ComfyUI 输出目录），无法构造并发生成场景"
                    % main.OUTPUTS)

    import threading
    from http.client import HTTPConnection

    def _get(path):
        """同步直连（不走 requests，保持与被测后端同线程语义）。"""
        c = HTTPConnection("127.0.0.1", 7788, timeout=90)
        try:
            c.request("GET", path)
            r = c.getresponse()
            r.read()
            return r.status
        finally:
            c.close()

    # 并发发起缩略图生成
    results = {}
    def _fetch(i, u):
        sep = "&" if "?" in u else "?"
        results[i] = _get(u + sep + "thumb=512")

    threads = [threading.Thread(target=_fetch, args=(i, u)) for i, u in enumerate(urls)]
    for t in threads:
        t.start()

    # 事件循环若被阻塞，这里的延迟会涨到秒级
    latencies = []
    for _ in range(6):
        a = time.time()
        _get("/api/v1/t2i/tasks?type=t2i_local&size=1")
        latencies.append((time.time() - a) * 1000)
        time.sleep(0.02)
    for t in threads:
        t.join()

    assert all(v == 200 for v in results.values()), "并发缩略图请求应全部 200：%s" % results
    worst = max(latencies)
    print("\n[THUMB] 并发生成 %d 张期间，列表接口延迟 %s ms，最差 %.0fms"
          % (len(urls), [round(x) for x in latencies], worst))
    assert worst < 900, (
        "缩略图生成阻塞了事件循环：并发期间列表接口最差延迟 %.0fms（修复前同步调用可达数秒）" % worst)


def test_page_thumb_transfer_is_small():
    """一页 40 张历史缩略图总量必须远小于原图（201.6MB → 实测 0.79MB）。"""
    urls = _history_images(PAGE_SIZE)
    if len(urls) < 5:
        pytest.skip("历史图片不足 5 张，样本无意义")
    sep = "&"
    total = 0
    for u in urls:
        _, h, _ = _http_get(ROOT + u + (sep if "?" in u else "?") + "thumb=512")
        assert h.get("content-type") == "image/webp", "%s 未走缩略图" % u
        total += int(h.get("content-length", 0))
    full = sum(int(h.get("content-length", 0)) for _, h, _ in
               [_http_get(ROOT + u) for u in urls])
    assert total <= PAGE_THUMB_LIMIT_BYTES, (
        "一页缩略图 %d 字节超过阈值 %d（原图 %d 字节）" % (total, PAGE_THUMB_LIMIT_BYTES, full))
    print("\n[THUMB] 一页 %d 张：原图 %.1fMB → 缩略图 %.2fMB（%.0fx）"
          % (len(urls), full / 1048576.0, total / 1048576.0, full / max(total, 1)))


# ---------------------------------------------------------------------------
# 2026-09-26 续：两套 /file 的交叉校验
#
# 【真正的坑】系统里有**两个** /file 实现：server/main.py（:7788 纯 API，支持 thumb）
# 与 web_app.py（:8099 页面服务，浏览器实际请求的就是它，此前完全不认识 thumb）。
# 前端的所有 /file?...&thumb=512 都打到 8099 被静默忽略 → F15 的缩略图
# 「加过了却一直没生效」，用户感受到的卡顿毫无改善。
# 下面两条用例把「两侧必须一致 + 8099 必须真的回缩略图」钉死，防止再次漂移。
# ---------------------------------------------------------------------------
ROOT8099 = "http://127.0.0.1:8099"


def _web_app_thumb_settings():
    """以**子进程**导入 web_app 取缩略图常量，避免污染当前 pytest 进程。"""
    import json
    import subprocess
    code = (
        "import json,sys;sys.path.insert(0,r'%s');import web_app;"
        "print(json.dumps({'sizes':list(web_app.THUMB_SIZES),'dir':web_app.THUMB_DIR,"
        "'max':web_app.THUMB_MAX_SRC_BYTES}))"
        % os.path.dirname(_SERVER)
    )
    try:
        p = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=180)
    except Exception:
        return None
    if p.returncode != 0:
        return None
    line = [l for l in p.stdout.strip().splitlines() if l.startswith("{")]
    if not line:
        return None
    return json.loads(line[-1])


def test_webapp_thumb_matches_main_cache_path():
    """两套 /file 必须共用同一份缩略图缓存规则，否则会各写一份、互相永远打不中。"""
    got = _web_app_thumb_settings()
    if got is None:
        pytest.skip("web_app 无法导入（跳过）")
    assert got["sizes"] == list(main.THUMB_SIZES), "缩略图尺寸白名单不一致：%s vs %s" % (
        got["sizes"], list(main.THUMB_SIZES))
    assert got["max"] == main.THUMB_MAX_SRC_BYTES, "超大原图阈值不一致"
    assert os.path.abspath(got["dir"]) == os.path.abspath(main.THUMB_DIR), (
        "缩略图缓存目录不一致：%s vs %s（会导致一侧重建、另一侧永远 miss）" % (
            got["dir"], main.THUMB_DIR))
    # 文件名规则逐字符对齐：main.thumbnail_path() 与 web_app 的拼接格式必须等价
    src = os.path.join(main.OUTPUTS, "t2i_abc_0.png")
    assert main.thumbnail_path(src, 512) == os.path.join(main.THUMB_DIR, "512_t2i_abc_0.webp")
    assert "%d_%s.webp" % (512, os.path.splitext(os.path.basename(src))[0]) == "512_t2i_abc_0.webp"


def test_webapp_file_endpoint_serves_thumbnail():
    """浏览器请求的 :8099 /file 必须回 WebP 缩略图，且不带 thumb 时行为不变。"""
    urls = _history_images(1)
    if not urls:
        pytest.skip("无历史图片样本")
    u = urls[0]
    # web_app 是 HTTP/1.0、请求结束即关连接，urllib 必然抛 RemoteDisconnected，
    # 因此这里用「吞连接异常但保留断言」的方式：连不上 → skip，连上了但类型不对 → 照常失败。
    code, h, _ = _http_get_soft(ROOT8099 + u + ("&" if "?" in u else "?") + "thumb=512")
    assert code == 200 and h.get("content-type") == "image/webp", (
        "%s 经 :8099 未走缩略图（code=%s ct=%s）—— 这正是「缩略图加了却不生效」的复发点"
        % (u, code, h.get("content-type")))
    _, h2, _ = _http_get_soft(ROOT8099 + u)
    assert h2.get("content-type") in ("image/png", "image/jpeg"), (
        "不带 thumb 时回退类型变了：%s" % h2.get("content-type"))


def test_preview_rail_radio_uses_thumbnail():
    """预览弹窗胶片条 / 任务内缩略图必须走 thumb，且不得把原图直接绑到 <img src>。

    这是 2026-09-26 实测到的头号卡顿源：胶片条把「已加载全部历史 × 每张任务图」全量渲染成
    <img :src="e.url">，弹窗挂载瞬间 loading=lazy 判定视口附近 → 一次并发 28 个 8MB 原图
    （约 238MB / 6.6s），点开预览必然卡死。改为 thumbUrl() + 只渲染 railWindow 窗口后，
    同一次操作降到约 700KB。
    """
    # _SERVER 是 <repo>/server，其父目录即仓库根
    dlg = os.path.join(os.path.dirname(_SERVER), "src",
                       "modules", "t2i", "components", "T2iPreviewDialog.vue")
    with open(os.path.normpath(dlg), encoding="utf-8") as f:
        src = f.read()
    tmpl = src[src.find("<template>"):src.find("</template>")]
    # 截取「胶片条这一块」：从 .pv-rail 开头到右侧信息栏之前（.pv-rail 内嵌多个 div，
    # 不能按第一个 </div> 截断）
    rail = tmpl[tmpl.find('class="pv-rail"'):tmpl.find('class="pv-side"')]
    assert "thumbUrl(w.e.url)" in rail, "胶片条 <img src> 未走 thumbUrl()"
    assert "e.url\"" not in rail, "胶片条仍存在直接绑定原图的 src"
    assert "thumbUrl(it.url)" in tmpl, "任务内缩略图未走 thumbUrl()"
    # 窗口化：必须引入 RAIL_WINDOW 上限，否则历史一多就是上千个 <img>
    assert "RAIL_WINDOW" in src and "railWindow" in src, "胶片条未做窗口化渲染"
