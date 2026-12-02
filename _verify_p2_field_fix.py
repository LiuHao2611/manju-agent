"""验证 P2 修复后的字段映射（PUT /shots 接收 image_prompt/voiceover/dialogue/setting/negative_prompt/action）"""
import json
import urllib.request
import urllib.error
import uuid

BASE = "http://127.0.0.1:8099"
PID = "ac4bb044-fbf5-49cc-8dfb-4aed3da2ff99"  # 测试项目
# 先尝试 list segments 拿一个存在的
list_url = f"{BASE}/api/v1/projects/{PID}/segments"
try:
    req = urllib.request.Request(list_url)
    with urllib.request.urlopen(req, timeout=8) as r:
        segs = json.loads(r.read())
        segs = segs.get("segments") or segs.get("items") or []
        print(f"[LIST] 找到 {len(segs)} 个片段")
        if segs:
            SEG = segs[0]["segment_id"]
            print(f"[LIST] 选第一个: {SEG}")
        else:
            print("[LIST] 无片段，跳过 P2 写入验证")
            SEG = None
except Exception as e:
    print(f"[LIST] 失败: {e}")
    SEG = None

if SEG:
    # 构造 P2 修复后的完整 payload（对齐修改后的 ProjectPlanning.vue doImport）
    payload = {
        "shots": [
            {
                "caption": "分镜1",
                "description": "周岩站在教学楼走廊的雨棚下",
                # ★ 修复：键名 image_prompt（而非 prompt）
                "image_prompt": "周岩站在教学楼走廊的雨棚下 @[周岩] @[教学楼走廊]",
                "duration": 4,
                "shot_type": "medium",
                "camera_angle": "eye_level",
                "camera_movement": "static",
                "focal_length": "35mm",
                # ★ 修复：补全 voiceover/dialogue/action/setting/negative_prompt
                "voiceover": "清晨的风从走廊尽头吹来",
                "dialogue": "周岩：'今天...又是新的一天'",
                "action": "周岩推开门，走进教学楼",
                "setting": "清晨，教学楼走廊，光线斜射",
                "negative_prompt": "blurry, extra hands",
                "refs": [
                    {"asset_id": "role_001", "asset_type": "role", "name": "周岩"},
                    {"asset_id": "scene_001", "asset_type": "scene", "name": "教学楼走廊"},
                ],
            }
        ]
    }

    url = f"{BASE}/api/v1/projects/{PID}/segments/{SEG}/shots"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            result = json.loads(r.read())
            shots = result.get("shots", [])
            print(f"\n[PUT /shots] 成功，返回 {len(shots)} 条 shot")
            if shots:
                s = shots[0]
                # 关键字段落库验证
                print("\n=== 落库字段验证 ===")
                fields_to_check = [
                    "description", "image_prompt", "duration", "shot_type",
                    "camera_angle", "camera_movement", "focal_length",
                    "voiceover", "dialogue", "setting", "negative_prompt", "asset_refs"
                ]
                for k in fields_to_check:
                    v = s.get(k, "<MISSING>")
                    if isinstance(v, str) and len(v) > 50:
                        v = v[:50] + "..."
                    status = "✅" if v != "<MISSING>" and v not in ("", None) else "❌"
                    print(f"  {status} {k:20s} = {v!r}")

                # 关键：确认 image_prompt 不为空
                ip = s.get("image_prompt", "")
                if ip and "@[周岩]" in ip:
                    print(f"\n✅✅ 修复成功！image_prompt 已落库并含资产胶囊：{ip[:60]}...")
                else:
                    print(f"\n❌❌ image_prompt 落库失败：{ip!r}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        print(f"\n[PUT /shots] HTTP {e.code}: {body[:500]}")
    except Exception as e:
        print(f"\n[PUT /shots] 失败: {e}")
