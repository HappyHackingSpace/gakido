"""
ctypes bridge to the native TLS backend (Go + uTLS, built from ``native/``).

The backend reproduces a real browser's TLS ClientHello (JA3/JA4) and HTTP/2
framing ("Akamai" fingerprint) byte-for-byte, which the stdlib ``ssl`` path
cannot do. The shared library is optional: when it is not built,
:func:`is_available` returns ``False`` and callers fall back to the pure-Python
path.
"""

from __future__ import annotations

import base64
import ctypes
import json
import sys
import threading
from pathlib import Path

from gakido.errors import ConnectionError, GakidoError

_NATIVE_DIR = Path(__file__).resolve().parent / "_native"
_LIB_STEM = "libgakido_tls"


def _library_path() -> Path | None:
    if sys.platform == "win32":
        ext = "dll"
    elif sys.platform == "darwin":
        ext = "dylib"
    else:
        ext = "so"
    candidate = _NATIVE_DIR / f"{_LIB_STEM}.{ext}"
    return candidate if candidate.exists() else None


_lib: ctypes.CDLL | None = None
_lib_lock = threading.Lock()
_load_attempted = False


def _load() -> ctypes.CDLL | None:
    global _lib, _load_attempted
    if _lib is not None or _load_attempted:
        return _lib
    with _lib_lock:
        if _lib is not None or _load_attempted:
            return _lib
        _load_attempted = True
        path = _library_path()
        if path is None:
            return None
        try:
            lib = ctypes.CDLL(str(path))
            lib.GakidoRequest.argtypes = [ctypes.c_char_p]
            lib.GakidoRequest.restype = ctypes.c_void_p
            lib.GakidoFreeString.argtypes = [ctypes.c_void_p]
            lib.GakidoFreeString.restype = None
            # Optional: libraries built before GakidoProfiles existed lack it.
            if hasattr(lib, "GakidoProfiles"):
                lib.GakidoProfiles.argtypes = []
                lib.GakidoProfiles.restype = ctypes.c_void_p
            _lib = lib
        except (OSError, AttributeError):
            _lib = None
    return _lib


def is_available() -> bool:
    """Return True if the native backend shared library is loadable."""
    return _load() is not None


class NativeBackendError(GakidoError, RuntimeError):
    """
    Raised when the native backend reports an error for a request.

    Still a ``RuntimeError`` so existing ``except RuntimeError`` handlers keep
    working.
    """


class NativeConnectionError(NativeBackendError, ConnectionError):
    """
    Raised when the native backend fails at the network level before a
    response arrives (connect, TLS, proxy, timeout). A
    ``gakido.errors.ConnectionError``, so the default retry policy retries it.
    """


# Prefixes the Go backend (native/client.go) puts on errors that come from the
# network rather than from building the request. "read response body:" is left
# out on purpose: the server has already answered, so it may have acted on the
# request, and retrying could replay a non-idempotent one such as a POST.
_TRANSPORT_ERROR_PREFIXES = ("request failed:",)


def _error_from_message(message: str) -> NativeBackendError:
    """Map an error string from the native backend to an exception instance."""
    if message.startswith(_TRANSPORT_ERROR_PREFIXES):
        return NativeConnectionError(message)
    return NativeBackendError(message)


def request(spec: dict) -> dict:
    """
    Execute a single request through the native backend.

    ``spec`` matches the Go ``RequestSpec`` contract; the returned dict matches
    ``ResponseSpec`` with ``body`` decoded to bytes. Raises NativeBackendError
    if the backend is unavailable or reports an error.
    """
    lib = _load()
    if lib is None:
        raise NativeBackendError("native TLS backend is not available")

    payload = json.dumps(spec).encode("utf-8")
    ptr = lib.GakidoRequest(payload)
    if not ptr:
        raise NativeBackendError("native backend returned no response")
    try:
        raw = ctypes.cast(ptr, ctypes.c_char_p).value or b"{}"
    finally:
        lib.GakidoFreeString(ptr)

    result = json.loads(raw.decode("utf-8"))
    if result.get("error"):
        raise _error_from_message(result["error"])
    result["body"] = base64.b64decode(result.get("body_b64", "") or "")
    return result


def profile_names() -> list[str] | None:
    """
    Return the tls-client profile names the loaded native library knows, or
    None when the library is not available or predates this function.
    """
    lib = _load()
    if lib is None or not hasattr(lib, "GakidoProfiles"):
        return None
    ptr = lib.GakidoProfiles()
    if not ptr:
        return None
    try:
        raw = ctypes.cast(ptr, ctypes.c_char_p).value or b"[]"
    finally:
        lib.GakidoFreeString(ptr)
    return json.loads(raw.decode("utf-8"))
