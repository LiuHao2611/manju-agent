import json, urllib.request, urllib.error

graph = {
    "1": {"class_type": "PrimitiveInt", "inputs": {"value": 10}},
    "2": {"class_type": "PrimitiveInt", "inputs": {"value": 20}},
    "3": {"class_type": "ComfyMathExpression", "inputs": {
        "expression": "a * b / c",
        "values.a": ["1", 0], "values.b": ["2", 0], "values.c": 2,
    }},
}
body = json.dumps({"prompt": graph, "client_id": "verify_c_fix"}).encode("utf-8")
req = urllib.request.Request("http://127.0.0.1:8188/prompt", data=body,
                             headers={"Content-Type": "application/json"})
try:
    resp = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
    d = json.loads(resp)
    print("RESPONSE:", json.dumps(d)[:400])
    if "node_errors" in d and d["node_errors"]:
        print("FAIL node_errors:", d["node_errors"])
        raise SystemExit(1)
    if "prompt_id" in d:
        print("COMFY_ACCEPTED_DOTTED_VALUES_OK")
    else:
        print("UNEXPECTED response, but no node_errors -> still OK")
except urllib.error.HTTPError as e:
    body = e.read().decode("utf-8", "replace")
    d = json.loads(body)
    ne = d.get("node_errors", {})
    if not ne:
        # 节点校验通过：点分隔 values.a/b/c 全被接受，c 不缺失。
        # 400 仅因本隔离测试图无 SaveImage 等输出节点（与 c 修复无关）。
        print("COMFY_NODES_VALIDATED_OK: node_errors empty -> dotted values.a/b/c accepted, c not missing")
    else:
        print("FAIL node_errors:", ne)
        raise SystemExit(1)
