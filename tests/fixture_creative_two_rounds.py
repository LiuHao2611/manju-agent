# -*- coding: utf-8 -*-
"""为前端多轮迭代 UI 验证造一个「两轮创作」会话的夹具（写入当前活跃库）。

为什么需要它：
  `tests/verify_creative_refine.mjs` 的完整流程要真实调用在线模型。若账号额度被
  限流（Ark 的 Safe Experience Mode / SetLimitExceeded），UI 端到端就跑不出第 2 轮。
  本夹具用**真实的后端 Agent 代码**（start_creation / refine_creation）跑两轮，
  只把 LLM 调用 mock 掉，产出的会话与真实会话数据结构完全一致，
  前端因此可以验证：轮次分隔、轮次切换、追问入口、思考流轮次徽标。

用法：
    python tests/fixture_creative_two_rounds.py              # 造会话，打印 JSON
    python tests/fixture_creative_two_rounds.py --delete <sid>  # 删除造出的会话

增量选项（默认不改变原有行为，供「生成中思考流滚动」类验证使用）：
    --status 进行中   # 造完把会话状态置为指定值（模拟「创作进行中」）
    --pad 8           # 追加 N 条填充思考记录，保证思考流长到可滚动

注意：必须在仓库根目录执行，且 MANJU_DB_PATH 指向被测库（默认走 db.py 的配置）。
"""
import os
import sys
import json
import argparse

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
sys.path.insert(0, SERVER)
os.chdir(SERVER)

FINAL_1 = json.dumps({
    "prompt_zh": "穿旗袍的女子在雨夜街头回眸",
    "prompt_en": "a woman in cheongsam looking back on a rainy night street",
    "negative": "blurry, lowres",
    "variants": ["variant A"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    # 含一条缺词，便于验收脚本校验「缺词进缺词建议而非编造」（前端 .miss 渲染）
    "missing_tags": [{"zh": "琉璃光晕", "en": "", "category": "光影", "reason": "词库未收录"}],
}, ensure_ascii=False)

FINAL_2 = json.dumps({
    "prompt_zh": "红发女子穿旗袍在雨夜街头回眸，逆光勾边",
    "prompt_en": "a red-haired woman in cheongsam looking back on a rainy night street, backlight rim",
    "negative": "blurry, lowres",
    "variants": ["variant A2"],
    "used_tags": [{"zh": "旗袍", "en": "cheongsam"}],
    # 含一条缺词，便于验收脚本校验「缺词进缺词建议而非编造」（前端 .miss 渲染）
    "missing_tags": [{"zh": "霓虹倒影", "en": "", "category": "光影", "reason": "词库未收录"}],
}, ensure_ascii=False)


def _make_chat(seq):
    box = {"i": 0}

    def fake_chat(messages, tools=None, **kw):
        if tools is None:                      # 意图解析
            return {"content": "intent ok", "tool_calls": []}
        usage = {"prompt_tokens": 320, "completion_tokens": 140,
                 "prompt_tokens_details": {"cached_tokens": 64}}
        r = dict(seq[min(box["i"], len(seq) - 1)])
        r.setdefault("usage", usage)
        r.setdefault("model", "mock-model")
        box["i"] += 1
        return r

    return fake_chat


def build(title="[夹具] 两轮创作验证", status="", pad=0):
    import db
    from creative import sessions as CS
    from creative import agent as CA
    import creative.llm as llm

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title=title, mode="主题",
                              input_data={"text": "穿旗袍女子雨夜回眸"})
        sid = s["session_id"]

        orig = llm.chat
        try:
            llm.chat = _make_chat([{"content": FINAL_1, "tool_calls": []}])
            CA.start_creation(sid, mode="主题",
                              input_data={"text": "穿旗袍女子雨夜回眸"}, conn=conn)
            llm.chat = _make_chat([{"content": FINAL_2, "tool_calls": []}])
            CA.refine_creation(sid, "把头发改成红色，并加一点逆光", conn=conn)
        finally:
            llm.chat = orig

        # 填充记录：把思考流撑长到超出可视区（用于验证「用户上滑暂停自动跟随」）。
        # 用自然语言段落（非 JSON），前端按「AI 自由回答」渲染成高卡片，等价于真实长思维流。
        for i in range(int(pad)):
            CS.add_record(
                conn, sid, type_="思考",
                summary="[夹具] 分镜节奏推演 #%d" % (i + 1),
                full_text=(
                    "[夹具] 分镜节奏推演 #%d\n"
                    "第 %d 组镜头的景别按「远→中→近」递进，避免连续同景别造成视觉疲劳。\n"
                    "雨声底噪在每段转场处压低 6dB，给对白留出呼吸位；"
                    "旗袍的绸面反光只保留一处高光锚点，防止多光源互相争夺注意力。\n"
                    "情绪曲线在第 %d 拍进入谷底，为下一场的情绪反弹蓄势。\n"
                ) % (i + 1, i + 1, i + 1),
                model="fixture-mock", duration_ms=1200,
                in_tokens=300, out_tokens=180, round_no=1,
            )

        if status:
            CS.update_session(conn, sid, status=status)

        row = CS.get_session_row(conn, sid)
        return {"session_id": sid, "title": title,
                "round_no": row.get("round_no"),
                "status": row.get("status"),
                "nodes": len(CS.list_nodes(conn, sid)),
                "records": len(CS.list_records(conn, sid))}
    finally:
        conn.close()


def delete(sid):
    import db
    from creative import sessions as CS
    conn = db.get_conn()
    try:
        return {"session_id": sid, "deleted": CS.delete_session(conn, sid)}
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--delete", default="")
    ap.add_argument("--status", default="", help="造完把会话状态置为该值（如 进行中）")
    ap.add_argument("--pad", type=int, default=0, help="追加 N 条填充思考记录（把思考流撑长到可滚动）")
    args = ap.parse_args()
    out = delete(args.delete) if args.delete else build(status=args.status, pad=args.pad)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
