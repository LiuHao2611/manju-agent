"""Local mock for Volces ark Responses API (server-side call).
Returns a deterministic long reasoning summary + long assistant reply with unique
markers so the UI test can prove: (Bug1) exactly ONE reasoning card renders,
(Bug2) the reply streams token-by-token via incremental agent_message_chunk events.
"""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

REASON_MARKER = "【推理标记Z99】"
ANSWER_MARKER = "【正文标记Z99】"

reasoning = (REASON_MARKER + " 模型先分析用户意图：用户想要一段关于春天的描写。"
             + " 进一步思考结构：起承转合，先写风，再写柳，再写花，最后收束到人的感受。" * 25)
reply = (ANSWER_MARKER + " 春天来的时候，最先知道的是风。"
         + " 河边的柳枝悄悄抽出嫩芽，空气里有了湿润的甜，远处传来第一声布谷。" * 25)


class H(BaseHTTPRequestHandler):
    def _send(self):
        payload = {
            "id": "mock-ark-1",
            "output": [
                {"type": "reasoning", "summary": [{"type": "summary_text", "text": reasoning}]},
                {"type": "message", "role": "assistant",
                 "content": [{"type": "output_text", "text": reply}]}
            ]
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        # consume body (server sends JSON) then respond
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
        except Exception:
            pass
        self._send()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    srv = HTTPServer(("127.0.0.1", 8901), H)
    print("mock_ark listening on 127.0.0.1:8901", flush=True)
    srv.serve_forever()
