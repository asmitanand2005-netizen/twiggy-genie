"""A stand-in for Gemini: a tiny web server that answers from a script.

The app talks to it over HTTP exactly as it would to the real one, so these tests cover
everything except the model's own judgement.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def call(name, **arguments):
    """The model asks for one tool."""
    return calls((name, arguments))


def calls(*wanted):
    return {
        "content": None,
        "tool_calls": [
            {
                "id": f"call_{n}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
                # Gemini attaches a signature and rejects the next request without it.
                "extra_content": {"google": {"thought_signature": f"signed-{name}"}},
            }
            for n, (name, arguments) in enumerate(wanted)
        ],
    }


class FakeModel:
    def __init__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                status, reply = fake.answer(body)
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.reset()

    def reset(self):
        self.script = []  # what to answer, in order: text, call(...), or an error status
        self.requests = []

    def says(self, *answers):
        self.script = list(answers)

    def answer(self, body):
        self.requests.append(body)
        next_up = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(next_up, int):
            return next_up, {"error": {"message": "scripted failure"}}
        message = {"content": next_up} if isinstance(next_up, str) else next_up
        usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 130}
        return 200, {"choices": [{"message": {"role": "assistant", **message}}], "usage": usage}

    def offered(self, request=-1):
        """Names of the tools the app offered in a request."""
        return {t["function"]["name"] for t in self.requests[request].get("tools", [])}

    def stop(self):
        self.server.shutdown()
