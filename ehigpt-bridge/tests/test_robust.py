"""The bridge under abuse: odd requests, a client hanging up mid-stream, turns at once, a slow token refresh,
an internal error, and logs that never carry what the user said. Upstream is a fake on 127.0.0.1."""

import contextlib
import http.client
import io
import json
import socket
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import auth  # noqa: E402
import bridge  # noqa: E402
import test_bridge as tb  # noqa: E402  (helpers only)

SECRET_WORDS = "zibaldone di Recanati"  # what the user said: must never reach a log line


class EchoUpstream:
    """Answers each POST /responses with the text of its last user message, in `parts` deltas `gap` s apart;
    records whether the bridge hung up on it before it finished."""

    def __init__(self, parts=1, gap=0.0):
        self.cut_off, self.served = threading.Event(), 0
        up = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                said = [i["content"] for i in body["input"] if i.get("role") == "user"][-1]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    for i in range(parts):
                        self.wfile.write(tb.sse({"type": "response.output_text.delta", "delta": f"{said} {i}. "}))
                        self.wfile.flush()
                        time.sleep(gap)
                    self.wfile.write(tb.sse(tb.completed(tb.text_item(said))))
                    up.served += 1
                except OSError:
                    up.cut_off.set()

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}/v1"


class RobustTest(unittest.TestCase):
    # HTTPTest's fixture without its tests (subclassing would run them twice)
    secret, setUp, tearDown = tb.HTTPTest.secret, tb.HTTPTest.setUp, tb.HTTPTest.tearDown
    post, stream = tb.HTTPTest.post, tb.HTTPTest.stream

    def use(self, up):
        p = mock.patch.object(bridge, "API_BASE", up.base)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: (up.srv.shutdown(), up.srv.server_close()))

    def raw(self, data):
        """Bytes straight onto the socket -> the status line the bridge answers ("" if it hung up)."""
        with socket.create_connection(("127.0.0.1", self.srv.server_port), timeout=10) as s:
            s.sendall(data)
            got = s.makefile("rb").readline()
        return got.decode(errors="replace").strip()

    def test_odd_requests_get_an_answer_never_a_dropped_socket(self):
        tool_without_content = [{"role": "user", "content": "chi era Dante?"},
                                {"role": "assistant", "content": "", "tool_calls": [
                                    {"id": "c", "type": "function", "function": {"name": "stop", "arguments": "{}"}}]},
                                {"role": "tool", "tool_call_id": "c"}]
        self.up.replies = [(200, tb.sse(tb.completed(tb.text_item("Fatto."))))]
        self.assertEqual(self.post({"messages": tool_without_content})[0], 200)
        self.assertEqual(self.post(b"[" * 5000 + b"]" * 5000)[0], 400)  # deeper than json's recursion limit
        self.assertEqual(self.post({"messages": [{"role": "user", "content": "chi era Dante?"}], "tools": [{"type": "function"}]})[0], 400)
        self.assertEqual(self.post({"messages": [{"role": "user", "content": "chi era Dante?"}], "stream": "yes",
                                    "tools": "start_timer"})[0], 400)
        self.assertEqual(self.post(b"\xff\xfe")[0], 400)
        self.assertEqual(self.post({"messages": [{"role": "user", "content": None}]})[0], 400)
        self.assertIn(" 411 ", self.raw(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Type: application/json\r\n"
                                        b"Authorization: Bearer " + self.secret.encode() + b"\r\n\r\n"))
        self.assertIn(" 413 ", self.raw(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Type: application/json\r\n"
                                        b"Content-Length: -5\r\nAuthorization: Bearer " + self.secret.encode() + b"\r\n\r\n"))
        self.assertTrue(self.raw(b"GARBAGE\r\n\r\n"))  # HTTP/0.9 style: an error page, no status line

    def test_an_internal_error_is_a_500_not_silence(self):
        with mock.patch.object(bridge, "local_intent", side_effect=KeyError("boom")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            status, out = self.post({"messages": [{"role": "user", "content": SECRET_WORDS}]})
        self.assertEqual(status, 500)
        self.assertIn("message", out["error"])
        self.assertNotIn(SECRET_WORDS, err.getvalue())

    def test_client_hanging_up_mid_stream_stops_the_upstream_read(self):
        up = EchoUpstream(parts=200, gap=0.02)
        self.use(up)
        body = json.dumps({"messages": [{"role": "user", "content": "racconta"}], "stream": True}).encode()
        with socket.create_connection(("127.0.0.1", self.srv.server_port), timeout=10) as s:
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Type: application/json\r\nAuthorization: Bearer "
                      + self.secret.encode() + b"\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            f = s.makefile("rb")
            self.assertIn(b" 200 ", f.readline())
            while not f.readline().startswith(b"data: "):  # headers, then the first event: then barge-in
                pass
            f.close()
            s.shutdown(socket.SHUT_RDWR)
        self.assertTrue(up.cut_off.wait(3), "the bridge kept reading ChatGPT for a client that left")
        self.assertEqual(up.served, 0)

    def test_concurrent_turns_each_get_their_own_answer(self):
        up = EchoUpstream(parts=3, gap=0.01)
        self.use(up)
        got = {}

        def turn(i):
            got[i] = self.post({"messages": [{"role": "user", "content": f"domanda numero {i}"}]})

        threads = [threading.Thread(target=turn, args=(i,)) for i in range(16)]
        with contextlib.redirect_stderr(io.StringIO()):
            [t.start() for t in threads]
            [t.join(20) for t in threads]
        self.assertEqual({i: (s, o["choices"][0]["message"]["content"]) for i, (s, o) in got.items()},
                         {i: (200, f"domanda numero {i}") for i in range(16)})

    def test_slow_token_refresh_counts_against_the_turn_deadline(self):
        def slow(*a, **kw):
            time.sleep(0.6)
            return "AT"
        with mock.patch.object(bridge, "TURN_DEADLINE", 0.5), mock.patch.object(auth, "access_token", slow):
            started = time.monotonic()
            status, _ = self.post({"messages": [{"role": "user", "content": "chi era Dante?"}]})
        self.assertEqual(status, 504)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(self.up.bodies, [])  # no model call after the deadline

    def test_logs_never_carry_what_was_said(self):
        up = EchoUpstream(parts=2)
        self.use(up)
        msg = [{"role": "user", "content": SECRET_WORDS}]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.post({"messages": msg})                                     # the model
            self.stream({"messages": msg})                                    # the model, streamed
            self.post({"messages": [{"role": "user", "content": "che ore sono " + SECRET_WORDS}]})
            self.post({"messages": msg, "tools": [{"type": SECRET_WORDS}]})   # 400
            self.post({"messages": msg}, headers={"Authorization": "Bearer nope"})  # 401
            self.raw(f"POST /{SECRET_WORDS.replace(' ', '_')} HTTP/1.1\r\n\r\n".encode())
            self.raw(f"{SECRET_WORDS} HTTP/1.1\r\n\r\n".encode())        # a request line that is not one
        self.assertNotIn("zibaldone", err.getvalue())
        self.assertIn("turn gpt", err.getvalue())

    def test_connections_opened_ahead_and_never_used_are_dropped_quietly(self):
        # CyberTick's Assistant.warm connects sockets ahead; the unused ones time out or close with no request.
        # The idle timeout used to crash log_message (no self.command): "request failed: AttributeError" (12 nov).
        with mock.patch.object(self.srv.RequestHandlerClass, "timeout", 0.2), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            idle, closed = socket.create_connection(self.srv.server_address), socket.create_connection(self.srv.server_address)
            closed.close()
            idle.settimeout(2)
            self.assertEqual(idle.recv(1), b"")  # the bridge hung up on it
            idle.close()
            time.sleep(0.1)
            self.assertEqual(self.post({"messages": []})[0], 400)  # a real request still gets its line
        self.assertNotIn("request failed", err.getvalue())
        self.assertEqual(err.getvalue().count("POST"), 1)


if __name__ == "__main__":
    unittest.main()
