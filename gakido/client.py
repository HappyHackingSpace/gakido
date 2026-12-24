from __future__ import annotations

import base64
import json as json_lib
import urllib.parse

from gakido import native_tls
from gakido.compression import decode_body, get_accept_encoding
from gakido.headers import canonicalize_headers
from gakido.multipart import build_multipart
from gakido.impersonation import (
    get_profile,
    apply_ja3_overrides,
    apply_tls_configuration_options,
)
from gakido.models import Response
from gakido.redirects import (
    RedirectTracker,
    is_redirect,
    prepare_redirect,
    strip_sensitive_headers,
)
from gakido.streaming import StreamingResponse
from gakido.pool import ConnectionPool
from gakido.utils import parse_url
from gakido.backoff import retry_with_backoff
from gakido.rate_limit import TokenBucket, PerHostRateLimiter
from gakido.cache import CacheController, FileCache


def _resolve_tls_backend(tls_backend: str):
    """
    Decide whether to use the native TLS backend for this client.

    Returns the native_tls module when it should be used, or None to use the
    pure-Python path. Raises ValueError for an unknown mode and RuntimeError
    when "native" is required but the shared library is not built.
    """
    if tls_backend == "stdlib":
        return None
    if tls_backend not in ("auto", "native"):
        raise ValueError(
            f"tls_backend must be 'auto', 'native' or 'stdlib', got {tls_backend!r}"
        )
    if native_tls.is_available():
        return native_tls
    if tls_backend == "native":
        raise RuntimeError(
            "tls_backend='native' requires the native TLS library; build it with "
            "`make -C native build` (needs Go). Use tls_backend='auto' to fall "
            "back to the pure-Python path when it is not built."
        )
    return None


class Client:
    """
    Minimal synchronous client optimized for deterministic header/TLS behavior.

    Args:
        impersonate: Browser profile to impersonate (default: "chrome_120")
        timeout: Request timeout in seconds
        verify: Whether to verify SSL certificates
        max_per_host: Maximum connections per host
        connection_health_check: Verify pooled connections are still usable
            before reusing them; stale connections are closed and replaced
            (default: False)
        connection_idle_timeout: Close pooled connections idle for more than
            this many seconds; None disables the check (default: None)
        proxies: List of proxy URLs
        ja3: Custom JA3 fingerprint overrides
        tls_configuration_options: Custom TLS options
        force_http1: Force HTTP/1.1 only (default: False, so ALPN negotiates h2
            like a real browser; set True to restrict to HTTP/1.1)
        tls_backend: TLS backend for HTTPS requests. "auto" (default) uses the
            native Go + uTLS backend for a browser-accurate JA3/JA4 ClientHello
            when its shared library is built, otherwise falls back to the
            pure-Python stdlib path; "native" requires the native backend;
            "stdlib" always uses the pure-Python path.
        auto_decompress: Automatically decompress gzip/deflate/br responses (default: True)
        follow_redirects: Follow 3xx redirects automatically (default: False)
        max_redirects: Maximum redirect hops before TooManyRedirectsError is
            raised (default: 10); circular redirects raise CircularRedirectError
        rate_limit: Global rate limit (requests per second), None to disable
        rate_limit_capacity: Burst capacity for rate limiter (defaults to rate_limit)
        rate_limit_per_host: Per-host rate limit (requests per second), None to disable
        rate_limit_blocking: If True, wait when rate limited; if False, raise RateLimitExceeded
        cache: Enable HTTP response caching (bool or CacheBackend instance)
        cache_dir: Directory for file-based cache (default: ~/.cache/gakido)
        cache_ttl: Default cache TTL in seconds (default: 3600)
    """

    def __init__(
        self,
        impersonate: str = "chrome_120",
        timeout: float = 10.0,
        verify: bool = True,
        max_per_host: int = 4,
        connection_health_check: bool = False,
        connection_idle_timeout: float | None = None,
        proxies: list[str] | None = None,
        ja3: dict | None = None,
        tls_configuration_options: dict | None = None,
        force_http1: bool = False,
        tls_backend: str = "auto",
        auto_decompress: bool = True,
        follow_redirects: bool = False,
        max_redirects: int = 10,
        max_retries: int = 0,
        retry_base_delay: float = 1.0,
        retry_max_delay: float = 60.0,
        retry_jitter: bool = True,
        rate_limit: float | None = None,
        rate_limit_capacity: float | None = None,
        rate_limit_per_host: float | None = None,
        rate_limit_blocking: bool = True,
        cache: bool | object = False,
        cache_dir: str | None = None,
        cache_ttl: int = 3600,
    ) -> None:
        profile = get_profile(impersonate)
        if force_http1:
            profile.setdefault("tls", {})["alpn"] = ["http/1.1"]
            profile.setdefault("http2", {})["alpn"] = ["http/1.1"]
        profile = apply_tls_configuration_options(profile, tls_configuration_options)
        self.profile = apply_ja3_overrides(profile, ja3)
        self.pool = ConnectionPool(
            profile=self.profile,
            timeout=timeout,
            verify=verify,
            max_per_host=max_per_host,
            health_check=connection_health_check,
            idle_timeout=connection_idle_timeout,
        )
        self.timeout = timeout
        self.verify = verify
        self.force_http1 = force_http1
        # Native TLS backend (Go + uTLS) for browser-accurate JA3/JA4 on HTTPS.
        # "auto" uses it when the shared library is built, else falls back to the
        # stdlib path; "native" requires it; "stdlib" never uses it.
        self.tls_backend = tls_backend
        self._native_tls = _resolve_tls_backend(tls_backend)
        self.proxies = proxies or []
        self.auto_decompress = auto_decompress
        # Redirect configuration
        if max_redirects < 0:
            raise ValueError("max_redirects must be >= 0")
        self.follow_redirects = follow_redirects
        self.max_redirects = max_redirects
        # Retry configuration
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self.retry_jitter = retry_jitter
        # Rate limiting configuration
        self._rate_limiter: TokenBucket | None = None
        self._per_host_limiter: PerHostRateLimiter | None = None
        if rate_limit is not None:
            self._rate_limiter = TokenBucket(
                rate=rate_limit,
                capacity=rate_limit_capacity,
                blocking=rate_limit_blocking,
            )
        if rate_limit_per_host is not None:
            self._per_host_limiter = PerHostRateLimiter(
                rate=rate_limit_per_host,
                capacity=rate_limit_capacity,
                blocking=rate_limit_blocking,
            )
        # Cache configuration
        self._cache: CacheController | None = None
        self._cache_ttl = cache_ttl
        if cache is True:
            # Enable file-based cache with default or custom directory
            cache_path = cache_dir or "~/.cache/gakido"
            self._cache = CacheController(FileCache(cache_path, default_ttl=cache_ttl))
        elif cache is not False:
            # Assume it's a custom cache backend
            from gakido.cache import CacheBackend

            if isinstance(cache, CacheBackend):
                self._cache = CacheController(cache)
            else:
                raise TypeError("cache must be bool or CacheBackend instance")

    def _make_request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        data: bytes | str | dict[str, str] | None = None,
        json: object | None = None,
        files: dict[str, bytes | tuple[str, bytes, str | None]] | None = None,
        proxy: str | None = None,
    ) -> Response:
        parsed, host, port, path = parse_url(url)
        body: bytes | None = None
        final_headers: dict[str, str] = {"Host": host}

        # Set Accept-Encoding based on profile and auto_decompress setting
        # User-provided headers can override this
        accept_encoding = get_accept_encoding(self.profile, self.auto_decompress)
        if accept_encoding:
            final_headers["Accept-Encoding"] = accept_encoding

        if files:
            ctype, body = build_multipart(
                data if isinstance(data, dict) else None, files
            )
            final_headers["Content-Type"] = ctype
            final_headers["Content-Length"] = str(len(body))
        elif json is not None:
            body = json_lib.dumps(json).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")
            final_headers.setdefault("Content-Length", str(len(body)))
        elif data is not None:
            if isinstance(data, bytes):
                body = data
            elif isinstance(data, str):
                body = data.encode("utf-8")
            elif isinstance(data, dict):
                body = urllib.parse.urlencode(data).encode("utf-8")
                final_headers.setdefault(
                    "Content-Type", "application/x-www-form-urlencoded; charset=utf-8"
                )
            else:
                raise TypeError("Unsupported data type for request body")
            final_headers.setdefault("Content-Length", str(len(body)))
        else:
            final_headers.setdefault("Content-Length", "0") if method in (
                "POST",
                "PUT",
            ) else None

        default_headers = list(self.profile.get("headers", {}).get("default", []))
        order = self.profile.get("headers", {}).get("order", [])
        # Merge: defaults -> computed (host/content-length/etc) -> user overrides.
        merged_headers = canonicalize_headers(
            default_headers,
            {**final_headers, **(headers or {})},
            order=order,
        )
        # Ensure Connection keep-alive by default.
        seen_conn = any(name.lower() == "connection" for name, _ in merged_headers)
        if not seen_conn:
            merged_headers.insert(1, ("Connection", "keep-alive"))

        # Unified proxy handling (HTTP and SOCKS5)
        proxy_url: str | None = None
        target_path = path
        if proxy or self.proxies:
            proxy_url = proxy or self.proxies[0]
            p = urllib.parse.urlparse(proxy_url)
            if p.scheme.lower() == "http":
                # HTTP proxy: connect to proxy; use absolute-form request path
                target_host, target_port = p.hostname or "", p.port or 80
                target_path = url
            elif p.scheme.lower() in ("socks5", "socks5h"):
                # SOCKS5 proxy: connection logic handled in Connection; keep target host/port for pool key
                target_host, target_port = host, port
            else:
                raise ValueError(f"Unsupported proxy scheme: {p.scheme}")

        else:
            target_host, target_port = host, port

        # The native TLS backend (Go + uTLS) manages its own TCP/TLS/HTTP2 and
        # reproduces a byte-accurate browser ClientHello, so route HTTPS through
        # it and bypass the pure-Python connection pool entirely.
        if self._native_tls is not None and parsed.scheme == "https":
            return self._native_request(method, url, merged_headers, body, proxy_url)

        conn = self.pool.acquire(
            parsed.scheme, target_host, target_port, proxy_url=proxy_url
        )
        try:
            response = conn.request(method.upper(), target_path, merged_headers, body)
        except Exception:
            conn.close()
            raise

        if not conn.closed:
            self.pool.release(conn)
        return response

    def _native_request(
        self,
        method: str,
        url: str,
        merged_headers: list[tuple[str, str]],
        body: bytes | None,
        proxy_url: str | None,
    ) -> Response:
        """Perform an HTTPS request through the native TLS backend."""
        spec = {
            "method": method.upper(),
            "url": url,
            "headers": [[name, value] for name, value in merged_headers],
            "header_order": [name for name, _ in merged_headers],
            "body_b64": base64.b64encode(body).decode("ascii") if body else "",
            "profile": self.profile.get("tls_client_profile", "chrome_120"),
            "proxy": proxy_url or "",
            "timeout_seconds": int(self.timeout) if self.timeout else 30,
            "insecure_skip_verify": not self.verify,
            "force_http1": self.force_http1,
            "follow_redirects": False,
            "permute_extensions": self.profile.get("tls_permute_extensions", False),
        }
        result = self._native_tls.request(spec)

        raw_headers = [(name, value) for name, value in result.get("headers", [])]
        raw_body = result["body"]
        if self.auto_decompress:
            content_encoding = ""
            for name, value in raw_headers:
                if name.lower() == "content-encoding":
                    content_encoding = value
                    break
            raw_body = decode_body(raw_body, content_encoding)

        proto = result.get("proto", "")
        version = "2" if "2" in proto else "1.1"
        return Response(result.get("status", 0), "", version, raw_headers, raw_body)

    def _send_with_retries(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None,
        data: bytes | str | dict[str, str] | None,
        json: object | None,
        files: dict[str, bytes | tuple[str, bytes, str | None]] | None,
        proxy: str | None,
    ) -> Response:
        """Send a single request, applying the configured retry policy."""
        if self.max_retries <= 0:
            # No retries, call directly
            return self._make_request(method, url, headers, data, json, files, proxy)
        # Apply retry decorator
        retry_decorator = retry_with_backoff(
            max_attempts=self.max_retries + 1,  # +1 for initial attempt
            base_delay=self.retry_base_delay,
            max_delay=self.retry_max_delay,
            jitter=self.retry_jitter,
        )
        return retry_decorator(self._make_request)(
            method, url, headers, data, json, files, proxy
        )

    def request(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        data: bytes | str | dict[str, str] | None = None,
        json: object | None = None,
        files: dict[str, bytes | tuple[str, bytes, str | None]] | None = None,
        proxy: str | None = None,
    ) -> Response:
        """
        Make an HTTP request with optional redirect following, retry logic
        and caching.

        Args:
            method: HTTP method (GET, POST, etc.)
            url: Request URL
            headers: Additional headers
            data: Request body
            json: JSON-serializable object to send as request body
            files: Multipart files
            proxy: Override proxy URL

        Returns:
            Response object
        """
        # Check cache for GET/HEAD requests (only if no request body)
        if (
            self._cache
            and method.upper() in ("GET", "HEAD")
            and not data
            and not json
            and not files
        ):
            cached_response = self._cache.get_cached_response(method, url, headers)
            if cached_response is not None:
                return cached_response

        # Apply rate limiting
        if self._rate_limiter is not None:
            self._rate_limiter.acquire()
        if self._per_host_limiter is not None:
            parsed, host, _, _ = parse_url(url)
            self._per_host_limiter.acquire(host)

        response = self._send_with_retries(
            method, url, headers, data, json, files, proxy
        )

        # Follow redirects with a hop limit and circular redirect detection.
        if self.follow_redirects:
            tracker = RedirectTracker(method, url, self.max_redirects)
            while is_redirect(response):
                next_method, next_url, keep_body = prepare_redirect(
                    method, url, response
                )
                tracker.follow(next_method, next_url, response)
                headers = strip_sensitive_headers(headers, url, next_url)
                if not keep_body:
                    data = json = files = None
                method, url = next_method, next_url
                response = self._send_with_retries(
                    method, url, headers, data, json, files, proxy
                )

        # Store in cache if enabled
        if self._cache:
            self._cache.cache_response(method, url, headers, response, self._cache_ttl)

        return response

    def stream(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        data: bytes | str | dict[str, str] | None = None,
        proxy: str | None = None,
        chunk_size: int = 8192,
    ) -> StreamingResponse:
        """
        Make a streaming HTTP request without loading entire body into memory.

        Args:
            method: HTTP method (GET, POST, etc.)
            url: Request URL
            headers: Additional headers
            data: Request body
            proxy: Override proxy URL
            chunk_size: Size of chunks to yield (default: 8192)

        Returns:
            StreamingResponse object - must be closed after use

        Example:
            with client.stream("GET", url) as response:
                for chunk in response.iter_bytes():
                    process(chunk)
        """
        parsed, host, port, path = parse_url(url)
        body: bytes | None = None
        final_headers: dict[str, str] = {"Host": host}

        accept_encoding = get_accept_encoding(self.profile, self.auto_decompress)
        if accept_encoding:
            final_headers["Accept-Encoding"] = accept_encoding

        if data is not None:
            if isinstance(data, bytes):
                body = data
            elif isinstance(data, str):
                body = data.encode("utf-8")
            elif isinstance(data, dict):
                body = urllib.parse.urlencode(data).encode("utf-8")
                final_headers.setdefault(
                    "Content-Type", "application/x-www-form-urlencoded; charset=utf-8"
                )
            else:
                raise TypeError("Unsupported data type for request body")
            final_headers.setdefault("Content-Length", str(len(body)))
        else:
            final_headers.setdefault("Content-Length", "0") if method in (
                "POST",
                "PUT",
            ) else None

        default_headers = list(self.profile.get("headers", {}).get("default", []))
        order = self.profile.get("headers", {}).get("order", [])
        merged_headers = canonicalize_headers(
            default_headers,
            {**final_headers, **(headers or {})},
            order=order,
        )
        seen_conn = any(name.lower() == "connection" for name, _ in merged_headers)
        if not seen_conn:
            merged_headers.insert(1, ("Connection", "keep-alive"))

        # Proxy handling
        proxy_url: str | None = None
        target_path = path
        if proxy or self.proxies:
            proxy_url = proxy or self.proxies[0]
            p = urllib.parse.urlparse(proxy_url)
            if p.scheme.lower() == "http":
                target_host, target_port = p.hostname or "", p.port or 80
                target_path = url
            elif p.scheme.lower() in ("socks5", "socks5h"):
                target_host, target_port = host, port
            else:
                raise ValueError(f"Unsupported proxy scheme: {p.scheme}")
        else:
            target_host, target_port = host, port

        from gakido.connection import Connection

        conn = Connection(
            target_host,
            target_port,
            parsed.scheme,
            self.profile,
            self.timeout,
            self.verify,
            proxy_url=proxy_url,
        )

        return conn.stream(
            method.upper(),
            target_path,
            merged_headers,
            body,
            auto_decompress=self.auto_decompress,
            chunk_size=chunk_size,
        )

    def get(
        self, url: str, headers: dict[str, str] | None = None, proxy: str | None = None
    ) -> Response:
        return self.request("GET", url, headers=headers, data=None, proxy=proxy)

    def post(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        data: bytes | str | dict[str, str] | None = None,
        json: object | None = None,
        proxy: str | None = None,
    ) -> Response:
        return self.request(
            "POST", url, headers=headers, data=data, json=json, proxy=proxy
        )

    def close(self) -> None:
        self.pool.close()

    def clear_cache(self) -> None:
        """Clear all cached responses."""
        if self._cache:
            self._cache.clear()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
