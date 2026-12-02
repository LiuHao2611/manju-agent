"""Streaming mock for ark Responses API. Emits reasoning deltas THEN answer deltas
with real delays, so we can verify the server relays them incrementally (real-time).
"""
import json, time
from http.server import BaseHTTPRequestHandler, HTTPServer

REASON_CHUNKS = list("我正在仔细思考这个问题的解法，需要给出完整回答。")
ANSWER_CHUNKS = list("这是流式输出的正文，应该逐字出现，而不是一次性全部蹦出来。")
DELAY = 0.18  # slow enough that "real-time relay" is distinguishable from "buffer-all-then-dump"


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
        except Exception:
            pass
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(ev, obj):
            self.wfile.write(("event: " + ev + "\ndata: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            time.sleep(DELAY)

        try:
            emit("response.created", {"type": "response.created", "response": {"id": "mock"}})
            emit("response.output_item.added",
                 {"type": "response.output_item.added", "output_index": 0,
                  "item": {"id": "rs_1", "type": "reasoning", "summary": [], "status": "in_progress"}})
            for ch in REASON_CHUNKS:
                emit("response.reasoning_summary_text.delta",
                     {"type": "response.reasoning_summary_text.delta", "summary_index": 0,
                      "delta": ch, "item_id": "rs_1", "output_index": 0})
            emit("response.output_item.added",
                 {"type": "response.output_item.added", "output_index": 1,
                  "item": {"id": "msg_1", "type": "message", "role": "assistant", "status": "in_progress"}})
            for ch in ANSWER_CHUNKS:
                emit("response.output_text.delta",
                     {"type": "response.output_text.delta", "output_index": 1, "delta": ch, "item_id": "msg_1"})
            emit("response.completed", {"type": "response.completed", "response": {"id": "mock"}})
        except (BrokenPipeError, OSError):
            pass

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    srv = HTTPServer(("127.0.0.1", 8901), H)
    print("mock_ark_stream listening on 127.0.0.1:8901", flush=True)
    srv.serve_forever()
