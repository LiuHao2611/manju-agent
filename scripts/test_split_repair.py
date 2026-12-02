"""验证 _extract_json_block 修复：LLM 输出含未加引号枚举值时应成功解析"""
import json, os, sys
sys.path.insert(0, r"D:\AI\manju_agent\server")
os.chdir(r"D:\AI\manju_agent\server")

from ai_local import _extract_json_block, _repair_json, _normalize_split_segments

# 模拟 LLM 真实输出（含未加引号的 50mm / eye_level / static / warm_cafe / 沉思）
LLM_OUTPUT = '''```json
[
    {
        "title": "回忆的碎片",
        "duration": 10,
        "scene_description": "周岩坐在床沿沉思",
        "characters": ["周岩"],
        "summary": "周岩在清晨的回忆中陷入了深思。",
        "shots": [
            {
                "shot_id": "s1",
                "duration": 3,
                "shot_type": "extreme_close_up",
                "camera_params": {
                    "focal_length": 50mm,
                    "angle": eye_level,
                    "movement": static
                },
                "scene_desc": "周岩紧闭双眼",
                "action_desc": "周岩靠在床沿沉思",
                "audio_desc": "",
                "refs": ["周岩"],
                "action": "周岩的手指轻轻敲打着床面",
                "dialogue": "",
                "style": {
                    "lighting": warm_cafe,
                    "mood": 沉思
                },
                "spatial": {
                    "composition": medium_close,
                    "subjects": ["周岩"]
                }
            }
        ]
    },
    {
        "title": "校园中的寻找",
        "duration": 8,
        "scene_description": "周岩在校园中寻找程晴",
        "characters": ["周岩"],
        "summary": "周岩在校园里四处寻找。",
        "shots": [
            {
                "shot_id": "s1",
                "duration": 3,
                "shot_type": "medium",
                "camera_params": {
                    "focal_length": 35mm,
                    "angle": shoulder,
                    "movement": handheld
                },
                "scene_desc": "周岩疾步走在校园",
                "action_desc": "周岩四处张望",
                "audio_desc": "",
                "refs": ["周岩"],
                "action": "周岩的眼睛快速扫视",
                "dialogue": "",
                "style": {
                    "lighting": natural_daylight,
                    "mood": 焦急
                },
                "spatial": {
                    "composition": over_shoulder,
                    "subjects": ["周岩"]
                }
            }
        ]
    }
]
```'''

# Test 1: repair_json
print("=== Test 1: _repair_json ===")
repaired = _repair_json(LLM_OUTPUT)
assert '50mm' not in repaired or '"50mm"' in repaired, "50mm not repaired"
assert 'eye_level' not in repaired or '"eye_level"' in repaired, "eye_level not repaired"
assert 'static' not in repaired or '"static"' in repaired, "static not repaired"
print("PASS: _repair_json works")

# Test 2: _extract_json_block
print("\n=== Test 2: _extract_json_block ===")
block = _extract_json_block(LLM_OUTPUT)
assert block is not None, "_extract_json_block returned None"
print(f"Extracted {len(block)} chars")
arr = json.loads(block)
assert isinstance(arr, list), f"Expected list, got {type(arr)}"
assert len(arr) == 2, f"Expected 2 segments, got {len(arr)}"
print(f"PASS: parsed {len(arr)} segments")

# Test 3: _normalize_split_segments
print("\n=== Test 3: _normalize_split_segments ===")
segs, err = _normalize_split_segments(arr)
assert err is None, f"Normalize error: {err}"
assert segs is not None, "segs is None"
assert len(segs) == 2, f"Expected 2 normalized segments, got {len(segs)}"
for i, seg in enumerate(segs):
    assert seg.get("title"), f"Segment {i} has no title"
    assert seg.get("shots"), f"Segment {i} has no shots"
    print(f"  [{i}] {seg['title']}: {len(seg['shots'])} shots, dur={seg['duration']}s")
print("PASS: normalization works")

print("\n=== ALL TESTS PASSED ===")