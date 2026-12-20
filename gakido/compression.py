"""
Compression utilities for automatic content decompression.

Supports gzip, deflate, brotli (br) and zstd encodings.
"""

from __future__ import annotations

import gzip
import importlib
import io
import zlib
from types import ModuleType

# Brotli is optional but included in dependencies
try:
    import brotli

    BROTLI_AVAILABLE = True
except ImportError:
    BROTLI_AVAILABLE = False


def _optional_module(name: str) -> ModuleType | None:
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


# zstd: the stdlib module on Python 3.14+, else the zstandard package (a
# dependency on older Pythons).
_stdlib_zstd = _optional_module("compression.zstd")
_zstandard = _optional_module("zstandard")

ZSTD_AVAILABLE = _stdlib_zstd is not None or _zstandard is not None


# Default Accept-Encoding value matching modern browsers
DEFAULT_ACCEPT_ENCODING = "gzip, deflate, br" if BROTLI_AVAILABLE else "gzip, deflate"


def decode_body(body: bytes, content_encoding: str) -> bytes:
    """
    Decode response body based on Content-Encoding header.

    Args:
        body: Raw response body bytes
        content_encoding: Value of Content-Encoding header

    Returns:
        Decoded body bytes
    """
    if not content_encoding or not body:
        return body

    encoding = content_encoding.lower().strip()

    # Handle multiple encodings (e.g., "gzip, br")
    # Process in reverse order as per HTTP spec
    encodings = [e.strip() for e in encoding.split(",")]

    result = body
    for enc in reversed(encodings):
        result = _decode_single(result, enc)

    return result


def _decode_single(body: bytes, encoding: str) -> bytes:
    """Decode body with a single encoding."""
    if encoding == "gzip":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(body)) as f:
                return f.read()
        except Exception:
            return body

    if encoding == "deflate":
        try:
            # Try raw deflate first (no header)
            return zlib.decompress(body, -zlib.MAX_WBITS)
        except Exception:
            try:
                # Fall back to zlib-wrapped deflate
                return zlib.decompress(body)
            except Exception:
                return body

    if encoding == "br":
        if not BROTLI_AVAILABLE:
            return body
        try:
            return brotli.decompress(body)
        except Exception:
            return body

    if encoding == "zstd":
        if not ZSTD_AVAILABLE:
            return body
        try:
            return _zstd_decompress(body)
        except Exception:
            return body

    # Unknown encoding, return as-is
    return body


def _zstd_decompress(body: bytes) -> bytes:
    """
    Decompress a zstd body. Servers stream zstd without the frame content size
    and may send several frames, so a plain one-shot decompress is not enough.
    """
    if _stdlib_zstd is not None:
        return _stdlib_zstd.decompress(body)  # handles multiple frames
    assert _zstandard is not None
    reader = _zstandard.ZstdDecompressor().stream_reader(
        io.BytesIO(body), read_across_frames=True
    )
    with reader:
        return reader.readall()


def _drop_undecodable(accept_encoding: str) -> str:
    """Remove encodings from an Accept-Encoding value that cannot be decoded."""
    unsupported = set()
    if not ZSTD_AVAILABLE:
        unsupported.add("zstd")
    if not BROTLI_AVAILABLE:
        unsupported.add("br")
    if not unsupported:
        return accept_encoding
    kept = [
        part.strip()
        for part in accept_encoding.split(",")
        if part.split(";")[0].strip().lower() not in unsupported
    ]
    return ", ".join(kept)


def get_accept_encoding(profile: dict, auto_decompress: bool = True) -> str | None:
    """
    Get the Accept-Encoding value based on profile and settings.

    Args:
        profile: Browser impersonation profile
        auto_decompress: Whether automatic decompression is enabled

    Returns:
        Accept-Encoding header value, or None to use profile default
    """
    if not auto_decompress:
        return "identity"

    # Check if profile has custom Accept-Encoding in default headers
    default_headers = profile.get("headers", {}).get("default", [])
    for name, value in default_headers:
        if name.lower() == "accept-encoding":
            # Never advertise an encoding we would hand back undecoded.
            return _drop_undecodable(value)

    # Use our default
    return DEFAULT_ACCEPT_ENCODING
