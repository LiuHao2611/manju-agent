# -*- coding: utf-8 -*-
"""后期时间线 v2 · 聚合服务（SPEC-DEV-006 T1）。

设计原则（docs/design/06 §7 硬规则）：
  · 时间线是**派生视图**，不改原始片段与音轨；本文件只读，不写任何表。
  · 时间轴的真源是「镜的时长」：镜按场、按镜号顺序累加成绝对时间。
  · 台词归属：若镜用 line_id 指向某句台词，就对齐到该镜起点；否则在场内按顺序铺开。
  · 超时的台词截断在场尾之前，不跨越到下一场（避免字幕串场）。

不落库理由：一旦把时间线存成表，就出现「镜改了但时间线没更新」的第二真源；
这里每次由镜与台词现算，保证永远一致。真要定稿，走 06 的版本快照（后续任务）。
"""
from common import ApiError

_DEFAULT_LINE_MS = 2000   # 台词没有 est_secs 时的兜底时长


def _row(r) -> dict:
    return dict(r) if r is not None else None


def _episode_guard(conn, episode_id: str) -> dict:
    ep = conn.execute(
        "SELECT * FROM script_episodes WHERE episode_id=?", (episode_id,)
    ).fetchone()
    if ep is None or ep["status"] == "dropped":
        raise ApiError("SCRIPT_EPISODE_NOT_FOUND")
    return _row(ep)


def build_timeline(conn, episode_id: str) -> dict:
    """集级多轨时间线：V1 画面 / A1 对白 / A2 音乐 / A3 音效 / S 字幕 / V2 贴图。"""
    ep = _episode_guard(conn, episode_id)

    scenes = conn.execute(
        'SELECT * FROM script_scenes WHERE episode_id=? AND status<>\'dropped\' ORDER BY "index"',
        (episode_id,),
    ).fetchall()

    v1, a1, subs, scene_groups = [], [], [], []
    cursor = 0            # 全局绝对时间（毫秒）
    shot_count = 0
    line_count = 0

    for sc in scenes:
        scene_start = cursor
        shots = conn.execute(
            'SELECT * FROM script_shots WHERE scene_id=? AND status<>\'dropped\' ORDER BY "index"',
            (sc["scene_id"],),
        ).fetchall()

        # ---- V1 画面：镜按顺序累加 ----
        for sh in shots:
            dur = int(sh["duration_ms"] or 3000)
            v1.append({
                "shot_id": sh["shot_id"],
                "scene_id": sc["scene_id"],
                "index": sh["index"],
                "start_ms": cursor,
                "dur_ms": dur,
                "label": "镜 %s" % sh["index"],
                "shot_size": sh["shot_size"],
                "camera_move": sh["camera_move"],
                "status": sh["status"],
                "qc_status": sh["qc_status"],
                "cost_est": sh["cost_est"] or 0,
            })
            cursor += dur
            shot_count += 1

        scene_end = cursor

        # ---- A1 对白 / S 字幕：场内台词按顺序铺开，已被镜引用的对齐到该镜 ----
        lines = conn.execute(
            'SELECT l.*, ch.name AS character_name FROM script_lines l'
            ' LEFT JOIN script_characters ch ON ch.character_id = l.character_id'
            ' WHERE l.scene_id=? AND l.status<>\'dropped\' ORDER BY l."index"',
            (sc["scene_id"],),
        ).fetchall()

        if lines:
            # 该场每个镜被哪句台词引用 → 对齐点
            anchor = {}
            for sh in shots:
                if sh["line_id"]:
                    anchor[sh["line_id"]] = next(
                        (c["start_ms"] for c in v1 if c["shot_id"] == sh["shot_id"]), scene_start
                    )
            t = scene_start
            for ln in lines:
                dur = int(round((ln["est_secs"] or 0) * 1000)) or _DEFAULT_LINE_MS
                start = anchor.get(ln["line_id"], t)
                # 不越界：台词不跨到下一场
                if start + dur > scene_end and scene_end > start:
                    dur = max(400, scene_end - start)
                item = {
                    "line_id": ln["line_id"],
                    "scene_id": sc["scene_id"],
                    "index": ln["index"],
                    "start_ms": start,
                    "dur_ms": dur,
                    "text": ln["text"],
                    "kind": ln["kind"],
                    "character_id": ln["character_id"],
                    "character_name": ln["character_name"],
                    "emotion": ln["emotion"],
                }
                subs.append(item)
                if ln["kind"] != "narration" or ln["character_id"]:
                    a1.append(dict(item))
                t = max(t, start + dur)
                line_count += 1

        scene_groups.append({
            "scene_id": sc["scene_id"],
            "index": sc["index"],
            "location": sc["location"],
            "time_weather": sc["time_weather"],
            "start_ms": scene_start,
            "end_ms": scene_end if scene_end > scene_start else scene_start + 1000,
            "shot_count": len(shots),
            "line_count": len(lines),
        })
        # 场与场之间留 0（转场由 06 的转场标记另存，这里不臆造时长）
        if scene_end == scene_start:
            cursor = scene_start + 1000

    total = max(cursor, 1)

    return {
        "episode": ep,
        "duration_ms": total,
        "scenes": scene_groups,
        "tracks": {
            "v2": [],              # 贴图/画中画：暂无实体，保留轨道位
            "v1": v1,
            "a1": a1,
            "a2": [],              # 音乐：由 05 模块的配乐方案提供，尚未接线
            "a3": [],              # 音效：同上
            "s": subs,
        },
        "stats": {
            "shot_count": shot_count,
            "line_count": line_count,
            "estimated_secs": round(total / 1000, 1),
            "cost_est": round(sum(c["cost_est"] for c in v1), 2),
        },
    }


# ---------------------------------------------------------------------------
# 导出前检查：把「能不能导出」变成一组可读结论，而不是一个灰按钮
# 依据 docs/design/06 §4.2 与 §7 硬规则。
# ---------------------------------------------------------------------------
def export_check(conn, episode_id: str) -> dict:
    tl = build_timeline(conn, episode_id)
    total_ms = tl["duration_ms"]
    shots = tl["tracks"]["v1"]
    items = []

    def add(ok, code, text, hint=""):
        items.append({"ok": ok, "code": code, "text": text, "hint": hint})

    # 1) 有没有内容
    add(len(shots) > 0, "has-shots",
        "本集有 %d 个镜头" % len(shots) if shots else "本集还没有分镜",
        "" if shots else "先回分镜工作台排镜")

    # 2) 未完成的镜（无法出片）
    pending = [s for s in shots if s["status"] not in ("done", "ready")]
    add(not pending, "shots-ready",
        "全部镜头可出片" if not pending else "%d 个镜头还在草稿/生成中" % len(pending),
        "" if not pending else "第 %s 镜" % "、".join(str(s["index"]) for s in pending[:5]))

    # 3) 质检未过
    qc_fail = [s for s in shots if s["qc_status"] == "fail"]
    add(not qc_fail, "qc-pass",
        "质检全部通过" if not qc_fail else "%d 个镜头质检未过" % len(qc_fail),
        "" if not qc_fail else "第 %s 镜" % "、".join(str(s["index"]) for s in qc_fail[:5]))

    # 4) 字幕与画面时长是否匹配（字幕超出总时长 = 串场风险）
    over = [s for s in tl["tracks"]["s"] if s["start_ms"] + s["dur_ms"] > total_ms + 50]
    add(not over, "subs-fit",
        "字幕都在时长内" if not over else "%d 条字幕超出本集时长" % len(over))

    # 5) 标识（合规硬规则：投稿导出必须带 AI 内容标识）
    #    标识本身在导出参数里选，这里只提示「必须勾选」，不假装已通过。
    add(True, "ai-mark",
        "导出时必须带 AI 生成内容标识",
        "平台要求：片内可读标识 + 元数据")

    # 6) 音乐授权（05 模块未接线，如实标为缺口）
    add(False, "music-license",
        "配乐授权尚未登记",
        "接入配乐方案后自动校验；当前请手动确认素材来源")

    blocking = [i for i in items if not i["ok"]]
    return {
        "episode_id": episode_id,
        "duration_ms": total_ms,
        "items": items,
        "blocking_count": len(blocking),
        "can_export": len(blocking) == 0,
    }
