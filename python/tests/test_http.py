import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from maza_sdk.errors import MazaTransportError, MazaValidationError
from maza_sdk.http import HttpClient, UrllibTransport


class _RedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", "http://127.0.0.1:1/final")
        self.end_headers()

    def log_message(self, format, *args):
        pass


class _RecordingHandler(BaseHTTPRequestHandler):
    seen_authorization = None

    def do_GET(self):
        type(self).seen_authorization = self.headers.get("Authorization")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, format, *args):
        pass


class HttpTransportTests(unittest.TestCase):
    def test_redirects_are_not_followed_by_default(self):
        server = HTTPServer(("127.0.0.1", 0), _RedirectHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/start"
            with self.assertRaises(MazaTransportError):
                UrllibTransport()(
                    "GET",
                    url,
                    {"authorization": "Bearer secret"},
                    None,
                    2,
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_cross_origin_redirect_strips_authorization(self):
        target = HTTPServer(("127.0.0.1", 0), _RecordingHandler)
        target_thread = Thread(target=target.serve_forever, daemon=True)
        target_thread.start()
        target_url = f"http://127.0.0.1:{target.server_address[1]}/final"

        class RedirectTo(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", target_url)
                self.end_headers()

            def log_message(self, format, *args):
                pass

        source = HTTPServer(("127.0.0.1", 0), RedirectTo)
        source_thread = Thread(target=source.serve_forever, daemon=True)
        source_thread.start()
        try:
            _RecordingHandler.seen_authorization = "unset"
            url = f"http://127.0.0.1:{source.server_address[1]}/start"
            response = UrllibTransport(follow_redirects=True)(
                "GET",
                url,
                {"authorization": "Bearer secret"},
                None,
                2,
            )
            self.assertEqual(response.status, 200)
            self.assertIsNone(_RecordingHandler.seen_authorization)
        finally:
            source.shutdown()
            source.server_close()
            source_thread.join(timeout=5)
            target.shutdown()
            target.server_close()
            target_thread.join(timeout=5)

    def test_plaintext_http_policy(self):
        with self.assertRaisesRegex(MazaValidationError, "https"):
            HttpClient(base_url="http://pay.example")
        self.assertIsNotNone(HttpClient(base_url="http://127.0.0.1:8443"))
        self.assertIsNotNone(
            HttpClient(base_url="http://pay.example", allow_insecure_http=True)
        )


if __name__ == "__main__":
    unittest.main()
