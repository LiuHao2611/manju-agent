# -*- coding: utf-8 -*-
"""创意工坊 / 灵感卡 8 项任务的后端验收（server/_creative_extras.py）。

用独立临时库（server/.tmp/*.db）跑 TestClient：
  * 不碰用户真实库（6 张 creative_* 表全落临时库）；
  * 不依赖真实 ARK / ComfyUI —— 需要在线模型的端点（inspire_image / img2story）
    只覆盖「参数校验与错误码」，不发起真实调用（避免消耗额度、无 key 时也不稳定）。

覆盖（对应 8 项任务）：
  任务1 创意工坊下游落地：hooks/save + hooks/list 持久化往返
  任务2 看图触发灵感：inspire_image 参数校验（4xx，非 500）
  任务3 从图到故事： img2story 参数校验（4xx，非 500）
  任务4 反推入库+审核队列：submit → pending → pending_count → review
        四动作（approve/modify/reject/personal）状态流转与副作用
  任务5 词条动态增长：word_stat 上报 → word_stats 加权排序
  任务6 导演 Agent 协同：director_check 冲突规则 + director_eval 落库与校验
  任务7 收藏词条+我的词库：personal_save/remove + favorite_toggle 往返
  任务8 错误码回归：**所有参数校验必须返回 4xx，绝不能回落 500**
        （回归保护：_creative_extras 曾使用未登记 name，导致 ApiError 回落
          (40001, 500)，本该 400 的校验全部冒泡成 500。）
"""
import json
import os
import sys
import tempfile

import pytest

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

_TMP = os.path.join(_SERVER, ".tmp")
os.makedirs(_TMP, exist_ok=True)
_fd, _DB = tempfile.mkstemp(suffix=".db", dir=_TMP)
os.close(_fd)
os.environ["MANJU_DB_PATH"] = _DB

import db  # noqa: E402
db.init_db()

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(main.app)
P = "/api/v1/creative"


@pytest.fixture(scope="module", autouse=True)
def _isolate_db():
    """确保本模块所有 creative_* 表落在独立临时库。"""
    db.DB_PATH = _DB
    db.init_db()
    yield


def _uniq(tag):
    """生成用例内唯一词条名，保证重复运行不互相干扰。"""
    return "%s_%s" % (tag, os.environ.get("PYTEST_XDIST_WORKER", "w") + str(id(tag))[-6:])


# ---------------------------------------------------------------- 任务 1
def test_task1_hook_save_and_list_roundtrip():
    """保存剧情钩子 → 列表能查回，且字段无丢失。"""
    r = client.post(P + "/hooks/save", json={
        "title": "雨夜重逢_hook", "characters": "女主、男主",
        "conflict": "身份悬殊", "hook": "她在雨里认出了他",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["code"] == 0, body
    hook_id = body["data"]["hook_id"]
    assert hook_id

    r2 = client.get(P + "/hooks/list")
    assert r2.status_code == 200, r2.text
    items = r2.json()["data"]["hooks"]
    hit = [h for h in items if h["hook_id"] == hook_id]
    assert len(hit) == 1, "保存的钩子未出现在列表中"
    h = hit[0]
    assert h["title"] == "雨夜重逢_hook"
    assert h["characters"] == "女主、男主"
    assert h["conflict"] == "身份悬殊"


def test_task1_hook_save_empty_title_is_400_not_500():
    """空标题必须 400（回归：未登记 name 曾让它变 500）。"""
    r = client.post(P + "/hooks/save", json={"title": ""})
    assert r.status_code == 400, "期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10010


# ---------------------------------------------------------------- 任务 2 / 3
@pytest.mark.parametrize("endpoint", ["/inspire_image", "/img2story"])
def test_task23_image_endpoints_reject_bad_params(endpoint):
    """看图触发 / 从图到故事：缺图或非法 URL 必须 400，且**不发起真实模型调用**。"""
    r = client.post(P + endpoint, json={})
    assert r.status_code == 400, "%s 空 body 期望 400，实际 %s" % (endpoint, r.status_code)
    assert r.json()["code"] == 10007  # NO_IMAGE

    r2 = client.post(P + endpoint, json={"image_url": "ftp://bad"})
    assert r2.status_code == 400, "非法协议期望 400，实际 %s" % r2.status_code
    assert r2.json()["code"] == 10008  # BAD_IMAGE_URL


# ---------------------------------------------------------------- 任务 4
def test_task4_submit_pending_review_full_flow():
    """反推入库 → 待审队列 → 审核四动作 → 状态与副作用。"""
    zh_approve = _uniq("词A通过")
    r = client.post(P + "/lex/submit", json={
        "zh": zh_approve, "en": "word a", "group_name": "风格", "source": "reverse_image",
    })
    assert r.status_code == 200, r.text
    pid_approve = r.json()["data"]["pending_id"]
    assert r.json()["data"]["status"] == "pending"

    # 待审列表可见
    r = client.get(P + "/lex/pending")
    assert r.status_code == 200
    assert any(i["pending_id"] == pid_approve for i in r.json()["data"]["items"])

    # 红点计数 ≥ 1
    r = client.get(P + "/lex/pending_count")
    assert r.status_code == 200
    assert r.json()["data"]["count"] >= 1, "待审计数（红点）未反映新词条"

    # approve → 状态转 approved，且**离开 pending 队列**
    r = client.post(P + "/lex/review", json={"pending_id": pid_approve, "action": "approve"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "approved"
    r = client.get(P + "/lex/pending")
    assert not any(i["pending_id"] == pid_approve for i in r.json()["data"]["items"]), \
        "approve 后仍留在待审队列"

    # 重复处理 → 409 ALREADY_DONE（曾因未登记 name 变成 500）
    r = client.post(P + "/lex/review", json={"pending_id": pid_approve, "action": "reject"})
    assert r.status_code == 409, "重复审核期望 409，实际 %s" % r.status_code
    assert r.json()["code"] == 20026

    # 不存在的记录 → 404
    r = client.post(P + "/lex/review", json={"pending_id": "not-exist-id", "action": "approve"})
    assert r.status_code == 404, "不存在的记录期望 404，实际 %s" % r.status_code

    # 非法 action → 400
    r = client.post(P + "/lex/review", json={"pending_id": pid_approve, "action": "bogus"})
    assert r.status_code == 400, "非法 action 期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10012


def test_task4_review_personal_writes_personal_lexicon():
    """action=personal → 状态转 personal，并写入个人词库（任务7 的联动入口）。"""
    zh = _uniq("词B仅个人")
    r = client.post(P + "/lex/submit", json={"zh": zh, "en": "word b"})
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["pending_id"]

    r = client.post(P + "/lex/review", json={
        "pending_id": pid, "action": "personal",
        "edits": {"group_name": "我的分组"},
    })
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "personal"

    r = client.get(P + "/lex/personal")
    assert r.status_code == 200
    items = r.json()["data"]["items"]
    assert any(i["zh"] == zh for i in items), "personal 动作未把词条写入个人词库"


def test_task4_review_modify_applies_edits():
    """action=modify → 用 edits 覆盖原值后入库。"""
    zh_old = _uniq("词C原名")
    r = client.post(P + "/lex/submit", json={"zh": zh_old, "en": "old"})
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["pending_id"]

    zh_new = _uniq("词C改后")
    r = client.post(P + "/lex/review", json={
        "pending_id": pid, "action": "modify", "edits": {"zh": zh_new, "en": "new"},
    })
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "approved"

    # 按 reviewed 状态能查到改名后的记录
    r = client.get(P + "/lex/pending", params={"status": "approved"})
    assert r.status_code == 200
    hit = [i for i in r.json()["data"]["items"] if i["pending_id"] == pid]
    assert hit, "modify 后查不到该记录"
    assert hit[0]["zh"] == zh_new, "edits.zh 未生效"
    assert hit[0]["en"] == "new", "edits.en 未生效"


def test_task4_submit_empty_zh_is_400():
    r = client.post(P + "/lex/submit", json={"zh": "   "})
    assert r.status_code == 400, "空中文名期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10011


# ---------------------------------------------------------------- 任务 5
def test_task5_word_stat_ranking_weights_success_over_adopt_over_add():
    """上报三类事件 → 排行按 success*10 + adopt*3 + add 加权降序。"""
    w_add, w_adopt, w_success = _uniq("仅加入"), _uniq("仅采纳"), _uniq("仅成功")
    for zh, kind in ((w_add, "add"), (w_adopt, "adopt"), (w_success, "success")):
        r = client.post(P + "/word_stat", json={"zh": zh, "en": zh, "kind": kind})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["recorded"] == kind

    r = client.get(P + "/word_stats", params={"limit": 200})
    assert r.status_code == 200
    items = r.json()["data"]["items"]
    score = {i["zh"]: i["score"] for i in items}
    assert score.get(w_success, 0) > score.get(w_adopt, 0) > score.get(w_add, 0), \
        "加权排序不符合 success>adopt>add：%s" % score

    # 分值为确切值。注意 delta 与权重是两层：
    #   kind=success → success_count += 10 → score += 10*10 = 100
    #   kind=adopt   → adopt_count   +=  5 → score +=  5*3  =  15
    #   kind=add     → add_count     +=  1 → score +=  1*1  =   1
    assert score[w_success] == 100, score
    assert score[w_adopt] == 15, score
    assert score[w_add] == 1, score


def test_task5_word_stat_empty_zh_is_400():
    r = client.post(P + "/word_stat", json={"zh": ""})
    assert r.status_code == 400, "空中文名期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10011


def test_task5_recall_empty_items_is_400():
    r = client.post(P + "/lex/recall", json={"items": []})
    assert r.status_code == 400, "空列表期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10013


# ---------------------------------------------------------------- 任务 6
def test_task6_director_check_detects_style_clash():
    """生成前冲突检查：写实+二次元 → warn，passed=False。"""
    r = client.post(P + "/director_check", json={"items": [
        {"zh": "写实", "neg": False},
        {"zh": "二次元", "neg": False},
    ]})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["passed"] is False, "明显冲突组合却判定通过"
    assert any("冲突" in i["msg"] for i in data["issues"]), data["issues"]


def test_task6_director_check_passes_clean_combo():
    """无冲突组合 → passed=True（无 warn 级问题）。"""
    r = client.post(P + "/director_check", json={"items": [
        {"zh": "电影感", "neg": False},
        {"zh": "夜景", "neg": False},
        {"zh": "8K超清", "neg": False},
    ]})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["passed"] is True, "干净组合却被判 warn：%s" % data["issues"]


def test_task6_director_check_bad_items_is_400():
    r = client.post(P + "/director_check", json={"items": "not-a-list"})
    assert r.status_code == 400, "items 非列表期望 400，实际 %s" % r.status_code
    assert r.json()["code"] == 10015


def test_task6_director_eval_empty_is_400_not_200():
    """回归：曾因 `or {}` 短路，空请求绕过校验返回 200 并写入空 adoption 记录。"""
    r = client.post(P + "/director_eval", json={})
    assert r.status_code == 400, "空卡片期望 400（曾 bug 返回 200 写脏数据），实际 %s" % r.status_code
    assert r.json()["code"] == 10016

    # 只给 card_title 也应放行（合法最小输入）
    r = client.post(P + "/director_eval", json={"card_title": "仅标题"})
    assert r.status_code == 200, r.text


def test_task6_director_eval_persists_and_listed():
    """采纳偏好落库 → adoptions/recent 能查回，字段完整。"""
    title = _uniq("采纳卡")
    r = client.post(P + "/director_eval", json={
        "card_type": "story", "card_title": title,
        "card_json": {"title": title}, "action": "adopt",
    })
    assert r.status_code == 200, r.text
    adopt_id = r.json()["data"]["adopt_id"]
    assert adopt_id

    r = client.get(P + "/adoptions/recent", params={"limit": 50})
    assert r.status_code == 200, r.text
    hit = [a for a in r.json()["data"]["items"] if a["adopt_id"] == adopt_id]
    assert hit, "落库的采纳记录未出现在 recent 列表"
    assert hit[0]["card_title"] == title
    assert hit[0]["action"] == "adopt"


# ---------------------------------------------------------------- 任务 7
def test_task7_personal_save_list_remove_roundtrip():
    """我的词库：保存 → 列表可见 → 删除后消失。"""
    zh = _uniq("我的词条")
    r = client.post(P + "/lex/personal_save", json={
        "zh": zh, "en": "my word", "group_name": "我的词库", "tags": ["常用"],
    })
    assert r.status_code == 200, r.text
    pid = r.json()["data"]["pid"]
    assert r.json()["data"]["zh"] == zh

    r = client.get(P + "/lex/personal")
    assert r.status_code == 200
    hit = [i for i in r.json()["data"]["items"] if i["pid"] == pid]
    assert hit, "保存后未出现在我的词库"
    assert json.loads(hit[0]["tags"] or "[]") == ["常用"], "tags 未正确持久化"

    r = client.post(P + "/lex/personal_remove", json={"pid": pid})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["deleted"] == 1

    r = client.get(P + "/lex/personal")
    assert not any(i["pid"] == pid for i in r.json()["data"]["items"]), "删除后仍在列表中"


def test_task7_favorite_toggle_on_then_off():
    """收藏切换：第一次 True，第二次 False，列表同步。"""
    zh = _uniq("收藏词")
    r = client.post(P + "/lex/favorite_toggle", json={"zh": zh, "en": "fav", "group_name": "风格"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["favored"] is True

    r = client.get(P + "/lex/favorites")
    assert r.status_code == 200
    assert any(i["zh"] == zh for i in r.json()["data"]["items"]), "收藏后未出现在收藏列表"

    r = client.post(P + "/lex/favorite_toggle", json={"zh": zh})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["favored"] is False, "二次切换应取消收藏"

    r = client.get(P + "/lex/favorites")
    assert not any(i["zh"] == zh for i in r.json()["data"]["items"]), "取消收藏后仍在列表"


@pytest.mark.parametrize("endpoint,payload,code", [
    ("/lex/personal_save", {"zh": ""}, 10011),
    ("/lex/personal_remove", {"pid": ""}, 10014),
    ("/lex/favorite_toggle", {"zh": ""}, 10011),
])
def test_task7_param_validation_returns_400(endpoint, payload, code):
    r = client.post(P + endpoint, json=payload)
    assert r.status_code == 400, "%s 期望 400，实际 %s" % (endpoint, r.status_code)
    assert r.json()["code"] == code


# ---------------------------------------------------------------- 任务 8：错误码回归
def test_task8_all_creative_errors_are_4xx_never_500():
    """任务8 核心回归：所有参数校验错误必须 4xx，**绝不能**回落 500。

    背景：ApiError(name) 的 name 必须在 common.ERROR_CODES 登记，未登记会回落
    (40001, 500)。_creative_extras 曾使用 16 个未登记 name，导致本该 400 的
    校验全部冒泡成 500 —— 前端无法区分「参数填错」与「服务器炸了」。
    """
    cases = [
        ("/hooks/save", {"title": ""}),
        ("/lex/submit", {"zh": ""}),
        ("/lex/review", {"pending_id": "", "action": "approve"}),
        ("/lex/review", {"pending_id": "x", "action": "bogus"}),
        ("/lex/recall", {"items": []}),
        ("/lex/personal_save", {"zh": ""}),
        ("/lex/personal_remove", {"pid": ""}),
        ("/lex/favorite_toggle", {"zh": ""}),
        ("/word_stat", {"zh": ""}),
        ("/director_check", {"items": "x"}),
        ("/director_eval", {}),
        ("/inspire_image", {}),
        ("/img2story", {"image_url": "bad"}),
    ]
    bad = []
    for path, payload in cases:
        r = client.post(P + path, json=payload)
        if r.status_code >= 500:
            bad.append((path, r.status_code, r.text[:80]))
    assert not bad, "以下端点把业务/参数错误冒泡成 5xx：%s" % bad


def test_task8_error_names_all_registered_in_error_codes():
    """静态回归：全部后端 ApiError name 都必须在 ERROR_CODES 登记。

    这是 test_task8_all_creative_errors_are_4xx_never_500 的**根因级**保护：
    白盒扫描源码里的 ApiError("XXX")，逐个核对登记表，新增端点漏登记会立刻失败。

    【2026-09-15 规范化】扫描范围从 _creative_extras.py 扩大到创意工坊相关全部后端源码：
    routers.py（创意工坊 /creative/* 端点所在）+ creative/*.py（agent/memory/skills 等）。
    此前只扫 _creative_extras.py，导致 routers.py 里 7 个 /creative/* 端点的未登记 name
    与技能整包落盘新增的 2 个 name 长期漏网、静默回落 HTTP 500。
    """
    import re
    import glob
    from common import ERROR_CODES

    targets = [
        os.path.join(_SERVER, "_creative_extras.py"),
        os.path.join(_SERVER, "routers.py"),
    ]
    targets += sorted(glob.glob(os.path.join(_SERVER, "creative", "*.py")))

    names = set()
    for src in targets:
        with open(src, encoding="utf-8") as f:
            names |= set(re.findall(r'ApiError\(\s*"([A-Z_][A-Z0-9_]*)"', f.read()))
    assert names, "未扫描到任何 ApiError name，正则或文件路径可能已失效"

    missing = sorted(n for n in names if n not in ERROR_CODES)
    assert not missing, (
        "以下 ApiError name 未在 common.ERROR_CODES 登记，会回落 HTTP 500：%s\n"
        "请在 ERROR_CODES 补登并指定正确的 HTTP 状态码（参数类 400 / 业务 4xx / 第三方 5xx）。"
        % missing
    )


def test_error_codes_no_duplicate_key_and_no_code_conflict():
    """静态回归：common.ERROR_CODES 字面量不得有重复键，且码值不得互相冲突。

    背景（2026-09-15 规范化）：此前 ERROR_CODES 里 SKILL_NOT_FOUND 出现两次
    （40407 被 40420 覆盖成死键），另有 5 组码值冲突（如 ROLE_NAME_DUP 与
    ROLE_SAVE_FAIL 同为 20031、MEMORY_EMPTY 与 BAD_ROLE 同为 10017），一个码
    对应两个语义，前端与日志无法据码定位问题。本测试用 ast 解析字面量，防回归。
    """
    import ast

    src = os.path.join(_SERVER, "common.py")
    with open(src, encoding="utf-8") as f:
        tree = ast.parse(f.read())

    dup_keys, conflicts, owner = [], [], {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "ERROR_CODES"
                        for t in node.targets)
                and isinstance(node.value, ast.Dict)):
            seen = set()
            for k, v in zip(node.value.keys, node.value.values):
                key = getattr(k, "value", None)
                if key in seen:
                    dup_keys.append(key)
                seen.add(key)
                if (isinstance(v, ast.Tuple) and v.elts
                        and isinstance(v.elts[0], ast.Constant)):
                    code = v.elts[0].value
                    if code in owner and owner[code] != key:
                        conflicts.append((code, owner[code], key))
                    else:
                        owner[code] = key

    assert not dup_keys, "ERROR_CODES 存在重复键（后者覆盖前者，前者成死键）：%s" % dup_keys
    assert not conflicts, (
        "ERROR_CODES 码值冲突（同一码被两个 name 占用）：%s"
        % [("码%s" % c[0], c[1], c[2]) for c in conflicts]
    )
