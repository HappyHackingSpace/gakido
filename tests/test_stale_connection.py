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


class _CountingServer(http.server.ThreadingHTTPServer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed_connections = threading.Semaphore(0)

    def shutdown_request(self, request):
        super().shutdown_request(request)
        self.closed_connections.release()


@pytest.fixture
def closing_server():
    server = _CountingServer(("127.0.0.1", 0), _ClosingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_default_client_does_not_reuse_a_closed_connection(closing_server):
    url = f"http://127.0.0.1:{closing_server.server_address[1]}/"
    statuses = []
    with Client(tls_backend="stdlib") as client:
        for _ in range(3):
            statuses.append(client.get(url).status_code)
            # Reuse is only stale once the server has really closed its side.
            assert closing_server.closed_connections.acquire(timeout=5)
    assert statuses == [200, 200, 200]
