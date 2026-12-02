"""查当前 /object_info：CLIPLoader 是否含 qwen_3_8b、LoraLoaderModelOnly 选项数。
判断是否 ComfyUI 已重扫目录（识别 text_encoders 里的 qwen_3_8b）。"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
for t in ('CLIPLoader', 'LoraLoaderModelOnly', 'ModelSamplingAuraFlow'):
    try:
        info = json.loads(urllib.request.urlopen('http://127.0.0.1:8188/object_info/' + t, timeout=20).read())
        spec = (info.get(t) or {}).get('input', {}).get('required', {})
        # CLIPLoader 的 clip_name 是枚举 list
        names = None
        for k, v in spec.items():
            if isinstance(v, list) and v and isinstance(v[0], list):
                names = v[0]
                break
        if names is not None:
            has = [n for n in names if 'qwen_3_8b' in str(n)]
            print('%s: 选项数=%d, 含qwen_3_8b=%s' % (t, len(names), has))
        else:
            print('%s: required 键=%s' % (t, list(spec.keys())))
    except Exception as e:
        print('%s: ERROR %s' % (t, e))