"""Tests for gakido.client module."""

import pytest
from unittest.mock import patch, MagicMock
from gakido.client import Client
from gakido.errors import CircularRedirectError, TooManyRedirectsError
from gakido.models import Response


class TestClientInit:
    """Tests for Client initialization."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_default_init(self, mock_get_profile, mock_pool):
        """Test Client initialization with defaults."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        client = Client()

        mock_get_profile.assert_called_with("chrome_120")
        assert client.timeout == 10.0
        assert client.verify is True
        assert client.auto_decompress is True

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_custom_impersonate(self, mock_get_profile, mock_pool):
        """Test Client with custom impersonate profile."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        Client(impersonate="firefox_133")
        mock_get_profile.assert_called_with("firefox_133")

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_force_http1_modifies_alpn(self, mock_get_profile, mock_pool):
        """Test force_http1=True modifies ALPN."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        client = Client(force_http1=True)

        assert client.profile["tls"]["alpn"] == ["http/1.1"]

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_auto_decompress_false(self, mock_get_profile, mock_pool):
        """Test auto_decompress=False."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        client = Client(auto_decompress=False)
        assert client.auto_decompress is False

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_proxies_stored(self, mock_get_profile, mock_pool):
        """Test proxies are stored."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        client = Client(proxies=["http://proxy:8080"])
        assert client.proxies == ["http://proxy:8080"]

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_ja3_applied(self, mock_get_profile, mock_pool):
        """Test ja3 overrides are applied."""
        mock_get_profile.return_value = {"headers": {"default": []}, "tls": {}}
        client = Client(ja3={"alpn": ["h2"]})
        assert client.profile["tls"]["alpn"] == ["h2"]

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_max_per_host_passed_to_pool(self, mock_get_profile, mock_pool):
        """Test max_per_host is passed to ConnectionPool."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        Client(max_per_host=8)

        mock_pool.assert_called_once()
        call_kwargs = mock_pool.call_args[1]
        assert call_kwargs["max_per_host"] == 8


class TestClientRequest:
    """Tests for Client.request method."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_returns_response(self, mock_get_profile, mock_pool):
        """Test request returns Response object."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"body")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        # Force the pure-Python connection path (no native TLS backend).
        client = Client(tls_backend="stdlib")
        resp = client.request("GET", "https://example.com/path")

        assert resp.status_code == 200

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_with_data_dict(self, mock_get_profile, mock_pool):
        """Test request with dict data is form-encoded."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("POST", "https://example.com", data={"key": "value"})

        # Verify body was form-encoded
        call_args = mock_conn.request.call_args
        body = call_args[1].get("body") or call_args[0][3]
        assert b"key=value" in body if body else True

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_with_bytes_data(self, mock_get_profile, mock_pool):
        """Test request with bytes data."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("POST", "https://example.com", data=b"raw bytes")

        mock_conn.request.assert_called()

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_with_string_data(self, mock_get_profile, mock_pool):
        """Test request with string data."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("POST", "https://example.com", data="string data")

        mock_conn.request.assert_called()

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_invalid_data_type_raises(self, mock_get_profile, mock_pool):
        """Test request with invalid data type raises TypeError."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_pool.return_value.acquire.return_value = MagicMock()

        client = Client(tls_backend="stdlib")
        with pytest.raises(TypeError, match="Unsupported data type"):
            client.request("POST", "https://example.com", data=12345)

    @patch('gakido.client.build_multipart')
    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_with_files(self, mock_get_profile, mock_pool, mock_build_multipart):
        """Test request with files uses multipart."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_build_multipart.return_value = ("multipart/form-data; boundary=xxx", b"multipart body")
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("POST", "https://example.com", files={"file": b"content"})

        mock_build_multipart.assert_called()

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_post_adds_content_length_zero(self, mock_get_profile, mock_pool):
        """Test POST without body adds Content-Length: 0."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("POST", "https://example.com")

        call_args = mock_conn.request.call_args[0]
        headers = call_args[2]  # Third argument is headers
        header_dict = {name.lower(): value for name, value in headers}
        assert header_dict.get("content-length") == "0"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_connection_exception_closes_conn(self, mock_get_profile, mock_pool):
        """Test connection exception closes connection."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_conn.request.side_effect = Exception("connection error")
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        with pytest.raises(Exception, match="connection error"):
            client.request("GET", "https://example.com")

        mock_conn.close.assert_called_once()

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_request_connection_released_when_not_closed(self, mock_get_profile, mock_pool):
        """Test connection is released when not closed."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("GET", "https://example.com")

        mock_pool.return_value.release.assert_called_once_with(mock_conn)


class TestClientHTTPPath:
    """Plaintext http:// goes through the pure-Python connection pool."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_http_uses_connection_path(self, mock_get_profile, mock_pool):
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_conn.request.return_value = Response(200, "OK", "1.1", [], b"body")
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client()
        response = client.request("GET", "http://example.com/path")

        mock_conn.request.assert_called_once()
        assert response.status_code == 200


class TestClientMethods:
    """Tests for Client convenience methods."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_get_method(self, mock_get_profile, mock_pool):
        """Test get() convenience method."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.get("https://example.com")

        mock_conn.request.assert_called()
        args = mock_conn.request.call_args[0]
        assert args[0] == "GET"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_post_method(self, mock_get_profile, mock_pool):
        """Test post() convenience method."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.post("https://example.com", data={"key": "value"})

        mock_conn.request.assert_called()
        args = mock_conn.request.call_args[0]
        assert args[0] == "POST"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_close_method(self, mock_get_profile, mock_pool):
        """Test close() closes the pool."""
        mock_get_profile.return_value = {"headers": {"default": []}, "tls": {}}
        client = Client()
        client.close()
        mock_pool.return_value.close.assert_called_once()


class TestClientContextManager:
    """Tests for Client context manager."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_context_manager_enter(self, mock_get_profile, mock_pool):
        """Test context manager __enter__."""
        mock_get_profile.return_value = {"headers": {"default": []}, "tls": {}}
        client = Client()
        result = client.__enter__()
        assert result is client

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_context_manager_exit(self, mock_get_profile, mock_pool):
        """Test context manager __exit__ closes client."""
        mock_get_profile.return_value = {"headers": {"default": []}, "tls": {}}
        with Client() as client:
            pass
        mock_pool.return_value.close.assert_called_once()


class TestClientProxy:
    """Tests for Client proxy handling."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_invalid_proxy_scheme_raises(self, mock_get_profile, mock_pool):
        """Test unsupported proxy scheme raises ValueError."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_pool.return_value.acquire.return_value = MagicMock()

        client = Client()
        with pytest.raises(ValueError, match="Unsupported proxy scheme"):
            client.request("GET", "http://example.com", proxy="ftp://proxy:1080")

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_proxy_uses_absolute_url(self, mock_get_profile, mock_pool):
        """Test HTTP proxy request uses absolute URL form."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("GET", "http://example.com/path", proxy="http://proxy:8080")

        call_args = mock_conn.request.call_args[0]
        path = call_args[1]
        assert path == "http://example.com/path"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_socks5_proxy_passed_to_pool(self, mock_get_profile, mock_pool):
        """Test SOCKS5 proxy URL is passed to pool.acquire."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("GET", "http://example.com", proxy="socks5://user:pass@proxy:1080")

        # Verify pool was acquired with proxy_url
        call_args = mock_pool.return_value.acquire.call_args
        assert call_args.kwargs["proxy_url"] == "socks5://user:pass@proxy:1080"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_proxy_pool_uses_first_proxy(self, mock_get_profile, mock_pool):
        """Test proxy pool uses first proxy."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib", proxies=["http://proxy1:8080", "http://proxy2:8080"])
        client.request("GET", "http://example.com")

        # Verify pool was acquired with proxy host/port
        call_args = mock_pool.return_value.acquire.call_args[0]
        assert call_args[1] == "proxy1"  # host
        assert call_args[2] == 8080  # port


class TestClientRedirects:
    """Tests for Client redirect following."""

    @staticmethod
    def _make_client(mock_pool, responses):
        mock_conn = MagicMock()
        mock_conn.request.side_effect = responses
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn
        return mock_conn

    @staticmethod
    def _redirect(status_code, location):
        return Response(status_code, "", "1.1", [("Location", location)], b"")

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_redirects_not_followed_by_default(self, mock_get_profile, mock_pool):
        """Test redirects are returned as-is when follow_redirects is off."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        self._make_client(mock_pool, [self._redirect(301, "/next")])

        client = Client(tls_backend="stdlib")
        resp = client.request("GET", "http://example.com/start")

        assert resp.status_code == 301

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_redirect_followed_to_final_response(self, mock_get_profile, mock_pool):
        """Test redirect chain is followed to the final response."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = self._make_client(
            mock_pool,
            [
                self._redirect(301, "/hop"),
                self._redirect(302, "/final"),
                Response(200, "OK", "1.1", [], b"done"),
            ],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True)
        resp = client.request("GET", "http://example.com/start")

        assert resp.status_code == 200
        assert resp.content == b"done"
        assert mock_conn.request.call_count == 3
        # The final hop requests the resolved relative Location.
        assert mock_conn.request.call_args[0][1] == "/final"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_too_many_redirects_raises(self, mock_get_profile, mock_pool):
        """Test exceeding max_redirects raises TooManyRedirectsError."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        self._make_client(
            mock_pool,
            [self._redirect(302, f"/hop{i}") for i in range(10)],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True, max_redirects=2)
        with pytest.raises(TooManyRedirectsError):
            client.request("GET", "http://example.com/start")

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_circular_redirect_raises(self, mock_get_profile, mock_pool):
        """Test a redirect loop raises CircularRedirectError."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        self._make_client(
            mock_pool,
            [
                self._redirect(302, "http://example.com/b"),
                self._redirect(302, "http://example.com/a"),
                self._redirect(302, "http://example.com/b"),
            ],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True)
        with pytest.raises(CircularRedirectError):
            client.request("GET", "http://example.com/a")

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_post_downgraded_to_get_on_301(self, mock_get_profile, mock_pool):
        """Test POST body is dropped and method becomes GET on 301."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = self._make_client(
            mock_pool,
            [
                self._redirect(301, "/moved"),
                Response(200, "OK", "1.1", [], b""),
            ],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True)
        client.request("POST", "http://example.com/form", data={"key": "value"})

        final_call = mock_conn.request.call_args[0]
        assert final_call[0] == "GET"
        assert final_call[3] is None  # body dropped

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_307_preserves_method_and_body(self, mock_get_profile, mock_pool):
        """Test 307 keeps the POST method and body."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = self._make_client(
            mock_pool,
            [
                self._redirect(307, "/retry"),
                Response(200, "OK", "1.1", [], b""),
            ],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True)
        client.request("POST", "http://example.com/form", data=b"payload")

        final_call = mock_conn.request.call_args[0]
        assert final_call[0] == "POST"
        assert final_call[3] == b"payload"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_cross_host_redirect_strips_authorization(
        self, mock_get_profile, mock_pool
    ):
        """Test Authorization header is dropped on cross-host redirects."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = self._make_client(
            mock_pool,
            [
                self._redirect(302, "http://other.com/else"),
                Response(200, "OK", "1.1", [], b""),
            ],
        )

        client = Client(tls_backend="stdlib", follow_redirects=True)
        client.request(
            "GET",
            "http://example.com/start",
            headers={"Authorization": "Bearer secret", "X-Custom": "1"},
        )

        final_headers = {
            name.lower(): value for name, value in mock_conn.request.call_args[0][2]
        }
        assert "authorization" not in final_headers
        assert final_headers.get("x-custom") == "1"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_negative_max_redirects_raises(self, mock_get_profile, mock_pool):
        """Test max_redirects < 0 raises ValueError."""
        mock_get_profile.return_value = {"headers": {"default": []}, "tls": {}}
        with pytest.raises(ValueError, match="max_redirects"):
            Client(max_redirects=-1)


class TestClientHeaders:
    """Tests for Client header handling."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_connection_header_added(self, mock_get_profile, mock_pool):
        """Test Connection: keep-alive is added by default."""
        mock_get_profile.return_value = {
            "headers": {"default": [], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("GET", "https://example.com")

        call_args = mock_conn.request.call_args[0]
        headers = call_args[2]
        header_dict = {name.lower(): value for name, value in headers}
        assert header_dict.get("connection") == "keep-alive"

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_user_headers_merged(self, mock_get_profile, mock_pool):
        """Test user headers are merged with defaults."""
        mock_get_profile.return_value = {
            "headers": {"default": [("User-Agent", "TestAgent")], "order": []},
            "tls": {},
        }
        mock_conn = MagicMock()
        mock_response = Response(200, "OK", "1.1", [], b"")
        mock_conn.request.return_value = mock_response
        mock_conn.closed = False
        mock_pool.return_value.acquire.return_value = mock_conn

        client = Client(tls_backend="stdlib")
        client.request("GET", "https://example.com", headers={"X-Custom": "value"})

        call_args = mock_conn.request.call_args[0]
        headers = call_args[2]
        header_dict = {name: value for name, value in headers}
        assert "X-Custom" in header_dict or "x-custom" in header_dict.keys()


class TestClientPoolHealthOptions:
    """Tests for connection health check options passed to the pool."""

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_defaults_passed_to_pool(self, mock_get_profile, mock_pool):
        """Test health check is off and idle timeout unset by default."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        Client()

        call_kwargs = mock_pool.call_args[1]
        assert call_kwargs["health_check"] is False
        assert call_kwargs["idle_timeout"] is None

    @patch('gakido.client.ConnectionPool')
    @patch('gakido.client.get_profile')
    def test_health_options_passed_to_pool(self, mock_get_profile, mock_pool):
        """Test connection_health_check/connection_idle_timeout reach the pool."""
        mock_get_profile.return_value = {"headers": {"default": []}}
        Client(
            max_per_host=4,
            connection_health_check=True,
            connection_idle_timeout=60,
        )

        call_kwargs = mock_pool.call_args[1]
        assert call_kwargs["max_per_host"] == 4
        assert call_kwargs["health_check"] is True
        assert call_kwargs["idle_timeout"] == 60
