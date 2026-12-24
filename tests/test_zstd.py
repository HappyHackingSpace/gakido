"""zstd Content-Encoding support, and decoding on the sync HTTP/2 path.

Chrome profiles send ``Accept-Encoding: gzip, deflate, br, zstd``; servers that
pick zstd must not hand callers the still-compressed bytes. The payloads below
were produced by the zstd CLI (v1.5.7) and, like what servers stream, carry no
frame content size.
"""

import gzip
import http.server
import threading
from unittest.mock import MagicMock, patch

import brotli
import pytest

from gakido import Client, compression
from gakido.compression import decode_body, get_accept_encoding
from gakido.connection import Connection
from gakido.models import Response

ONE_FRAME = b"(\xb5/\xfd\x04X\xc5\x00\x00\x90hello zstd world, \x01\x00\n\x99a\x83jCL"
NO_CONTENT_SIZE = b"(\xb5/\xfd\x04X\xa9\x00\x00streamed without size\rd\x02\xd2"
TWO_FRAMES = (
    b"(\xb5/\xfd\x04XQ\x00\x00part one, 7Bl\xd1(\xb5/\xfd\x04XA\x00\x00part two\x9bTpr"
)


def test_zstd_is_available():
    assert compression.ZSTD_AVAILABLE


@pytest.mark.parametrize(
    "payload,expected",
    [
        (ONE_FRAME, b"hello zstd world, hello zstd world"),
        (NO_CONTENT_SIZE, b"streamed without size"),
        (TWO_FRAMES, b"part one, part two"),
    ],
)
def test_decode_zstd(payload, expected):
    assert decode_body(payload, "zstd") == expected


def test_decode_zstd_case_and_whitespace():
    assert decode_body(NO_CONTENT_SIZE, " ZSTD ") == b"streamed without size"


def test_decode_zstd_invalid_data_returns_body():
    assert decode_body(b"not zstd", "zstd") == b"not zstd"


def test_profile_accept_encoding_keeps_zstd_when_available():
    profile = {"headers": {"default": [("Accept-Encoding", "gzip, deflate, br, zstd")]}}
    assert get_accept_encoding(profile) == "gzip, deflate, br, zstd"


def test_accept_encoding_drops_zstd_without_decoder(monkeypatch):
    """Never advertise an encoding the client cannot decode."""
    monkeypatch.setattr(compression, "ZSTD_AVAILABLE", False)
    profile = {"headers": {"default": [("Accept-Encoding", "gzip, deflate, br, zstd")]}}
    assert get_accept_encoding(profile) == "gzip, deflate, br"


class _ZstdHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen_accept_encoding = self.headers.get("Accept-Encoding")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Encoding", "zstd")
        self.send_header("Content-Length", str(len(NO_CONTENT_SIZE)))
        self.end_headers()
        self.wfile.write(NO_CONTENT_SIZE)

    def log_message(self, *args):
        pass


@pytest.fixture
def zstd_server():
    server = http.server.HTTPServer(("127.0.0.1", 0), _ZstdHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_client_decodes_zstd_response_end_to_end(zstd_server):
    port = zstd_server.server_address[1]
    with Client(impersonate="chrome_144", tls_backend="stdlib") as client:
        resp = client.get(f"http://127.0.0.1:{port}/")
    assert "zstd" in zstd_server.seen_accept_encoding
    assert resp.content == b"streamed without size"
    assert resp.text == "streamed without size"


@pytest.mark.parametrize(
    "encoding,payload,expected",
    [
        ("gzip", gzip.compress(b"h2 gzip body"), b"h2 gzip body"),
        ("br", brotli.compress(b"h2 brotli body"), b"h2 brotli body"),
        ("zstd", NO_CONTENT_SIZE, b"streamed without size"),
    ],
)
@patch("gakido.connection.HTTP2Connection")
@patch("gakido.connection.ssl.create_default_context")
@patch("gakido.connection.socket.create_connection")
def test_sync_http2_response_is_decoded(
    mock_create_conn, mock_ssl_ctx, mock_h2_conn, encoding, payload, expected
):
    """The sync HTTP/2 path used to return every compressed body undecoded."""
    wrapped = MagicMock()
    wrapped.selected_alpn_protocol.return_value = "h2"
    mock_ssl_ctx.return_value.wrap_socket.return_value = wrapped
    mock_h2_conn.return_value.request.return_value = Response(
        200, "OK", "2", [("content-encoding", encoding)], payload
    )

    conn = Connection("example.com", 443, "https", {"tls": {"alpn": ["h2"]}})
    conn.connect()
    response = conn.request("GET", "/", [("Host", "example.com")])

    assert response.content == expected
    assert response.http_version == "2"
    assert response.raw_headers == [("content-encoding", encoding)]


def test_streaming_decodes_zstd_response(zstd_server):
    port = zstd_server.server_address[1]
    client = Client(impersonate="chrome_144", tls_backend="stdlib")
    with client.stream("GET", f"http://127.0.0.1:{port}/") as resp:
        body = b"".join(resp.iter_bytes())
    assert body == b"streamed without size"
