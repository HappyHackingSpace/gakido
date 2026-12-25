import http.server
import threading

import pytest

from gakido import Client


class _ClosingHandler(http.server.BaseHTTPRequestHandler):
    # HTTP/1.0 closes the connection after every response, like a server
    # that drops idle keep-alive connections.
    protocol_version = "HTTP/1.0"

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


@pytest.fixture
def closing_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ClosingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_default_client_does_not_reuse_a_closed_connection(closing_server):
    url = f"http://127.0.0.1:{closing_server.server_address[1]}/"
    with Client(tls_backend="stdlib") as client:
        statuses = [client.get(url).status_code for _ in range(3)]
    assert statuses == [200, 200, 200]
