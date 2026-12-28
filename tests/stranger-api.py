"""A stand-in for Claude's Messages API, which answers every call with one sentence. Usage: stranger-api.py <port>"""

import http.server
import json
import sys


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if "count_tokens" in self.path:
            return self.answer("application/json", b'{"input_tokens": 10}')
        block = {"type": "text", "text": "Nothing to do here."}
        message = {"id": "msg_stub", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}
        if not body.get("stream"):
            return self.answer("application/json", json.dumps(message | {"content": [block], "stop_reason": "end_turn"}).encode())
        events = [("message_start", {"message": message}),
                  ("content_block_start", {"index": 0, "content_block": block | {"text": ""}}),
                  ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": block["text"]}}),
                  ("content_block_stop", {"index": 0}),
                  ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 8}}),
                  ("message_stop", {})]
        self.answer("text/event-stream", "".join(f"event: {name}\ndata: {json.dumps({'type': name, **said})}\n\n" for name, said in events).encode())

    def do_GET(self) -> None:
        self.answer("application/json", b"{}")

    def answer(self, kind: str, body: bytes) -> None:
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
