# -*- coding: utf-8 -*-
"""为「思考流 live 气泡无法折叠」回归造一个专用夹具（写入当前活跃库）。

为什么需要它：
  verify_think_collapse_live.mjs 要验证：创作进行中、某条记录正在流式（live）时，
  用户点折叠后该气泡应保持折叠，不被 watch(liveRids) 在下一个 delta/轮询周期重新强制展开。
  真实流式需要模型调用（被红线禁止），因此这里用 DB 夹具直接造一条「进行中 + live 记录」，
  让 3s 轮询兜底每次重新赋值 current.value.records（新数组）→ 真实触发 watch(liveRids) 重放，
  从而在无模型的前提下复现并验证修复。

夹具结构（进行中）：
  1) 用户提问记录（普通）
  2) 普通 AI 思考记录（已完成，duration_ms 有值）
  3) live AI 思考记录（duration_ms 走默认 0 = 生产环境，summary='生成中…', 有 full_text）——思考流里最后一条

注意：标题用 "[气泡折叠]" 标记，避免与 verify_think_scroll_pause.mjs 用的 "[夹具]" 夹具互相
      抢 .first() 命中等干扰。必须在仓库根目录执行，MANJU_DB_PATH 指向被测库。
"""
import os
import sys
import json
import argparse

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
sys.path.insert(0, SERVER)
os.chdir(SERVER)


def build(title="[气泡折叠] 思考流live气泡", status="进行中"):
    import db
    from creative import sessions as CS

    conn = db.get_conn()
    try:
        s = CS.create_session(conn, title=title, mode="主题",
                               input_data={"text": "穿旗袍女子雨夜回眸"})
        sid = s["session_id"]

        # 1) 用户提问（普通）
        CS.add_record(conn, sid, type_="用户",
                      summary="穿旗袍女子雨夜回眸，要电影感",
                      full_text="穿旗袍女子雨夜回眸，要电影感",
                      round_no=1)

        # 2) 普通 AI 思考记录（已完成）
        CS.add_record(
            conn, sid, type_="思考",
            summary="镜头节奏推演：远→中→近递进",
            full_text=(
                "镜头节奏推演：\n"
                "第 1 组景别按「远→中→近」递进，避免连续同景别造成视觉疲劳。\n"
                "雨声底噪在每段转场处压低 6dB，给对白留出呼吸位。\n"
            ),
            model="fixture-mock", duration_ms=1200,
            in_tokens=300, out_tokens=180, round_no=1,
        )

        # 3) live AI 思考记录（正在流式）—— 这是被测对象，必须放在最后一条。
        # 刻意让 duration_ms 走默认 0（=生产环境：后端 stream.py:84 / sessions.add_record
        # 把流式记录的 duration_ms 落为 0，绝不为 NULL）。isLiveRec 现以后端真实哨兵
        # summary=="生成中…" 判定，duration_ms 不参与；若将来有人把 isLiveRec 改回
        # `duration_ms != null` 判定，本夹具（duration_ms=0）会让回归测试立即失败，兜住回归。
        CS.add_record(
            conn, sid, type_="思考",
            summary="生成中…",
            full_text=(
                "正在推演分镜细节：霓虹在湿地面上的倒影作为前景虚化，"
                "旗袍绸面只保留一处高光锚点……"
            ),
            model="fixture-mock", round_no=1,
        )
        conn.commit()

        if status:
            CS.update_session(conn, sid, status=status)

        row = CS.get_session_row(conn, sid)
        return {"session_id": sid, "title": title,
                "status": row.get("status"),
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
    ap.add_argument("--title", default="[气泡折叠] 思考流live气泡")
    ap.add_argument("--status", default="进行中")
    args = ap.parse_args()
    if args.delete:
        out = delete(args.delete)
    else:
        out = build(title=args.title, status=args.status)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
