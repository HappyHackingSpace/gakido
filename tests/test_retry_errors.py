"""Retry must fire on the exceptions gakido itself raises, not only on builtins.

Regression tests: ``gakido.errors.ConnectionError`` did not subclass the builtin
``ConnectionError``, and the native backend raised a plain ``RuntimeError``, so
``max_retries`` never retried a real connection failure on either path.
"""

import builtins
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from gakido import AsyncClient, Client, native_tls
from gakido.backoff import RetryError
from gakido.errors import ConnectionError, GakidoError, TLSNegotiationError

PROFILE = {
    "headers": {"default": [("User-Agent", "gakido")], "order": ["User-Agent"]},
    "tls": {},
}

NATIVE_OK = {"status": 200, "headers": [], "body": b"ok", "proto": "HTTP/2.0"}


# --- exception hierarchy -----------------------------------------------------


def test_connection_error_is_builtin_connection_error():
    err = ConnectionError("TCP connection failed: refused")
    assert isinstance(err, builtins.ConnectionError)
    assert isinstance(err, OSError)
    assert isinstance(err, GakidoError)
    assert str(err) == "TCP connection failed: refused"


def test_tls_negotiation_error_is_connection_error():
    assert issubclass(TLSNegotiationError, builtins.ConnectionError)


def test_native_backend_error_is_gakido_error_and_keeps_runtime_error():
    err = native_tls.NativeBackendError("invalid request spec: boom")
    assert isinstance(err, GakidoError)
    # Backwards compatibility: callers catching RuntimeError keep working.
    assert isinstance(err, RuntimeError)
    assert not isinstance(err, builtins.ConnectionError)


@pytest.mark.parametrize(
    "message",
    [
        'request failed: Get "https://127.0.0.1:1/x": dial tcp 127.0.0.1:1: '
        "connect: connection refused",
        'request failed: Get "https://example.com": context deadline exceeded',
    ],
)
def test_native_transport_failures_are_connection_errors(message):
    err = native_tls._error_from_message(message)
    assert isinstance(err, native_tls.NativeConnectionError)
    assert isinstance(err, native_tls.NativeBackendError)
    assert isinstance(err, ConnectionError)
    assert isinstance(err, builtins.ConnectionError)
    assert str(err) == message


@pytest.mark.parametrize(
    "message",
    [
        "invalid request spec: unexpected end of JSON input",
        "create client: unknown profile",
        "build request: parse url",
        "native backend panic: boom",
        # The server already answered, so replaying could repeat a POST.
        "read response body: unexpected EOF",
    ],
)
def test_native_non_transport_failures_are_not_connection_errors(message):
    err = native_tls._error_from_message(message)
    assert type(err) is native_tls.NativeBackendError
    assert not isinstance(err, builtins.ConnectionError)


# --- sync client, pure-Python path --------------------------------------------


@patch("gakido.client.ConnectionPool")
@patch("gakido.client.get_profile", return_value=PROFILE)
def test_client_retries_gakido_connection_error(_profile, mock_pool):
    ok = MagicMock(status_code=200)
    conn = MagicMock(closed=False)
    conn.request.side_effect = [ConnectionError("TCP connection failed: refused"), ok]
    mock_pool.return_value.acquire.return_value = conn

    client = Client(
        max_retries=2, retry_base_delay=0.001, retry_jitter=False, tls_backend="stdlib"
    )

    assert client.get("http://example.com") is ok
    assert conn.request.call_count == 2


def test_client_retries_real_connection_refused():
    """End to end: a closed local port raises gakido's ConnectionError, retried."""
    client = Client(
        max_retries=2,
        retry_base_delay=0.001,
        retry_jitter=False,
        tls_backend="stdlib",
        timeout=2,
    )
    with patch(
        "gakido.connection.socket.create_connection",
        side_effect=builtins.ConnectionRefusedError("refused"),
    ) as connect:
        with pytest.raises(RetryError) as excinfo:
            client.get("http://127.0.0.1:1/")
    assert connect.call_count == 3
    assert isinstance(excinfo.value.__cause__, ConnectionError)


# --- native backend -------------------------------------------------------------


def _native(*results):
    """Fake native module whose request() returns/raises ``results`` in order."""
    calls = MagicMock(side_effect=list(results))
    return SimpleNamespace(request=calls), calls


def test_client_retries_native_transport_failure():
    fake, calls = _native(
        native_tls._error_from_message("request failed: connection refused"),
        dict(NATIVE_OK),
    )
    client = Client(
        max_retries=2, retry_base_delay=0.001, retry_jitter=False, tls_backend="stdlib"
    )
    client._native_tls = fake

    resp = client.get("https://example.com")
    assert resp.status_code == 200
    assert calls.call_count == 2


def test_client_does_not_retry_native_spec_error():
    fake, calls = _native(native_tls.NativeBackendError("invalid request spec: x"))
    client = Client(
        max_retries=2, retry_base_delay=0.001, retry_jitter=False, tls_backend="stdlib"
    )
    client._native_tls = fake

    with pytest.raises(native_tls.NativeBackendError):
        client.get("https://example.com")
    assert calls.call_count == 1


async def test_async_client_retries_native_transport_failure():
    fake, calls = _native(
        native_tls._error_from_message("request failed: connection reset by peer"),
        dict(NATIVE_OK),
    )
    async with AsyncClient(
        max_retries=2, retry_base_delay=0.001, retry_jitter=False, tls_backend="stdlib"
    ) as client:
        client._native_tls = fake
        resp = await client.get("https://example.com")
    assert resp.status_code == 200
    assert calls.call_count == 2


def test_native_request_raises_classified_error(monkeypatch):
    """native_tls.request() maps the backend's error string to the right class."""

    class FakeLib:
        def GakidoRequest(self, payload):
            return 1

        def GakidoFreeString(self, ptr):
            pass

    monkeypatch.setattr(native_tls, "_load", lambda: FakeLib())
    monkeypatch.setattr(
        native_tls.ctypes,
        "cast",
        lambda ptr, typ: SimpleNamespace(
            value=b'{"error": "request failed: dial tcp: connection refused"}'
        ),
    )
    with pytest.raises(native_tls.NativeConnectionError):
        native_tls.request({})
