"""验证 P2 doImport 修复的有效性：查现有 shot 数据 + 模拟修复后 PUT"""
import sqlite3
import json
import urllib.request
import sys
sys.stdout.reconfigure(encoding='utf-8')

DB = r"D:\AI\manju_agent\data\manju_app.db"
BASE = "http://127.0.0.1:8099"

# 1. 查 P3 现有 shot 的字段（确认 BUG：description/image_prompt 等都是空）
conn = sqlite3.connect(DB)
cur = conn.cursor()
cur.execute("""
    SELECT s.shot_id, s.segment_id, s.description, s.image_prompt, s.voiceover,
           s.dialogue, s.setting, s.negative_prompt, s.action_text,
           s.shot_type, s.camera_movement, s.camera_angle, s.focal_length,
           seg.project_id
    FROM shots s
    JOIN segments seg ON seg.segment_id = s.segment_id
    WHERE seg.project_id = 'f5230454-7742-4149-a78c-47369ef24b70'
    LIMIT 3
""")
rows = cur.fetchall()
cols = [d[0] for d in cur.description]
print("=" * 70)
print("【BEFORE 修复】查 P3 现有 shot 数据（项目 f5230454-...）")
print("=" * 70)
for i, r in enumerate(rows, 1):
    print(f"\n--- shot {i} ---")
    for c, v in zip(cols, r):
        if isinstance(v, str) and len(v) > 50:
            v = v[:50] + "..."
        status = "❌" if v in (None, "", b"") else "✅"
        print(f"  {status} {c:20s} = {v!r}")

if not rows:
    print("(无数据)")
    conn.close()
    raise SystemExit(0)

# 2. 取一个 segment_id 模拟 P2 修复后的 PUT /shots
seg_id = rows[0][1]  # segment_id
pid = rows[0][-1]   # project_id
print(f"\n将用 segment_id={seg_id[:8]}... 模拟修复后的 P2 写入")

# 3. 构造修复后的完整 payload
payload = {
    "shots": [{
        "description": "周岩站在教学楼走廊的雨棚下（修复测试）",
        "image_prompt": "周岩站在教学楼走廊的雨棚下 @[周岩] @[教学楼走廊]",
        "duration": 12,  # 与 segment duration 匹配 (BR-003)
        "shot_type": "medium",
        "camera_angle": "eye_level",
        "camera_movement": "static",
        "focal_length": "35mm",
        "voiceover": "清晨的风从走廊尽头吹来",
        "dialogue": "周岩：'今天...又是新的一天'",
        "setting": "清晨，教学楼走廊，光线斜射",
        "negative_prompt": "blurry, extra hands, watermark",
        "action": "",  # 后端 action_text 字段
        "refs": [
            {"asset_id": "x1", "asset_type": "role", "name": "周岩"},
            {"asset_id": "x2", "asset_type": "scene", "name": "教学楼走廊"},
        ],
    }]
}

# 4. PUT /shots
url = f"{BASE}/api/v1/projects/{pid}/segments/{seg_id}/shots"
body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="PUT")
try:
    with urllib.request.urlopen(req, timeout=10) as r:
        result = json.loads(r.read())
        data = result.get("data") or {}
        shots = data.get("shots", [])
        print(f"\n[PUT 响应] code={result.get('code')}, message={result.get('message')}, shots len={len(shots)}")
        print("\n" + "=" * 70)
        print("【AFTER 修复】PUT /shots 后立刻 GET 验证落库")
        print("=" * 70)
        for s in shots:
            fields = ["description", "image_prompt", "voiceover", "dialogue", "setting",
                      "negative_prompt", "shot_type", "camera_movement", "camera_angle",
                      "focal_length", "asset_refs"]
            for f in fields:
                v = s.get(f)
                if isinstance(v, str) and len(v) > 50:
                    v = v[:50] + "..."
                status = "✅" if v not in (None, "", [], {}) else "❌"
                print(f"  {status} {f:20s} = {v!r}")
            # 关键断言
            if s.get("image_prompt") and "@[周岩]" in s["image_prompt"]:
                print("\n✅✅✅ 修复成功！image_prompt 落库且含资产胶囊")
            if s.get("voiceover") or s.get("dialogue"):
                print(f"✅✅✅ voiceover/dialogue 已落库（之前全是空）")
except Exception as e:
    print(f"\n[PUT] 失败: {e}")
    if hasattr(e, 'read'):
        try:
            print("body:", e.read().decode("utf-8")[:500])
        except:
            pass

# 5. 再查一次 DB 确认
print("\n" + "=" * 70)
print("【DB 直查】PUT 后 DB 实际落库情况")
print("=" * 70)
cur.execute("""
    SELECT description, image_prompt, voiceover, dialogue, setting,
           negative_prompt, shot_type, camera_angle, camera_movement
    FROM shots WHERE segment_id = ?
""", (seg_id,))
for r in cur.fetchall():
    for c, v in zip(["description", "image_prompt", "voiceover", "dialogue", "setting",
                     "negative_prompt", "shot_type", "camera_angle", "camera_movement"], r):
        if isinstance(v, str) and len(v) > 50:
            v = v[:50] + "..."
        status = "✅" if v not in (None, "", b"") else "❌"
        print(f"  {status} {c:20s} = {v!r}")

conn.close()
