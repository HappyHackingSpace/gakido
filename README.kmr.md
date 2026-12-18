## Gakido

[English](README.md) · Kurmancî

Clientekî HTTP yê CPython ê bi performansa bilind, ku li ser teqlîdkirina gerokan, xwedûrxistina ji anti-botan û lezê disekine.

### Taybetmendî
- Profîlên gerokan (navên alternatîf ên Chrome/Firefox/Safari/Edge/Tor)
- **Backenda TLS ya xwecihî (Go + uTLS)** ji bo ClientHelloya JA3/JA4 û şopa tiliyan a HTTP/2 ya gerokê ku bayt bi bayt rast e: riya `ssl` ya tenê Pythonê nikare van ji nû ve çêke
- Guhertinên TLSê yên bi şêwaza JA3/Akamai (`tls_configuration_options`, `ExtraFingerprints`)
- Piştgiriya HTTP/1.1, HTTP/2 û **HTTP/3 (QUIC)**
- HTTP/3 ji bo armancên Cloudflare û CDNê baştirkirî ye
- **Pêçandina otomatîk** (gzip, deflate, brotli) bi Accept-Encodinga li gorî profîlê
- Clientên sync + async, pooling a girêdanan
- Barkirinên multipart
- Clientekî WebSocket ê hindiktirîn
- **96 profîlên gerokan** (24 bingehîn + 72 navên alternatîf) ji bo Chrome, Firefox, Safari, Edge, Opera, Brave, Vivaldi, Tor
- [Benchmarka antibot](docs/antibot-benchmark.md) ji bo testkirina teqlîdkirinê li hember pergalên naskirinê

### Sazkirin

**pip:**
```bash
pip install gakido
pip install gakido[h3]     # with HTTP/3 support
pip install gakido[dev]    # development dependencies
```

**uv:**
```bash
uv add gakido
uv add gakido[h3]          # with HTTP/3 support
uv add gakido[dev]         # development dependencies
```

### Destpêka bilez (sync)
```python
from gakido import Client

c = Client(impersonate="chrome_120")  # force_http1 defaults to False (ALPN negotiates h2)
r = c.get("https://example.com")
print(r.status_code, r.text[:200])
```

### Async
```python
import asyncio
from gakido.aio import AsyncClient

async def main():
    async with AsyncClient(impersonate="chrome_120") as c:
        r = await c.get("https://httpbin.org/get")
        print(r.status_code)

asyncio.run(main())
```

### Barkirina multipart
```python
files = {"file": ("test.txt", b"hello", "text/plain")}
data = {"foo": "bar"}
with Client() as c:
    r = c.post("https://httpbin.org/post", data=data, files=files)
    print(r.json())
```

### Guhertinên TLSê (wekî JA3)
```python
from gakido import Client, ExtraFingerprints

ja3_str = "771,4866-4867-4865-49196,0-11-10,29,0"
extra_fp = ExtraFingerprints(alpn=["http/1.1"])

c = Client(
    impersonate="chrome_120",
    tls_configuration_options={"ja3_str": ja3_str, "extra_fp": extra_fp},
)
r = c.get("https://tls.browserleaks.com/json")
print(r.json().get("ja3_hash"))
```

### Backenda TLS ya xwecihî (JA3/JA4 ya wekî gerokê rast)

`ssl` ya stdlib a Pythonê nikare ClientHelloya TLSê ya gerokekê ji nû ve çêke,
ji ber vê yekê li ser riya tenê Pythonê JA3/JA4 wekî Python-OpenSSL xuya dikin û
bi hêsanî têne nîşankirin. Backenda xwecihî ya vebijarkî (Go +
[uTLS](https://github.com/refraction-networking/utls), bi rêya
[tls-client](https://github.com/bogdanfinn/tls-client)) ji bo profîla teqlîdkirî
ClientHelloyek **û** şopa tiliyan a HTTP/2 ya bayt bi bayt rast çêdike.

Wheelên Linux (x86_64) û macOS (arm64/x86_64) yên li ser PyPI pirtûkxaneya
xwecihî ya berê avakirî bi xwe re tînin, ji ber vê yekê li wir `pip install gakido`
wê bi xweber çalak dike. Li ser platformên din (mînak Windows), an ji belavkirina
çavkaniyê, wê carekê bi xwe ava bike (Go pêwîst e):

```bash
make -C native build        # outputs gakido/_native/libgakido_tls.{dylib,so,dll}
```

Paşê ew bi xweber tê bikaranîn:

```python
from gakido import Client

# tls_backend="auto" (default): native when built, else pure-Python fallback.
c = Client(impersonate="chrome_120")              # auto
c = Client(impersonate="chrome_120", tls_backend="native")   # require native
c = Client(impersonate="chrome_120", tls_backend="stdlib")   # force pure-Python

r = c.get("https://tls.peet.ws/api/all")
print(r.json()["tls"]["ja4"])                     # matches real Chrome
```

Heman daxwaz, heman `User-Agent`: tenê şopa tiliyan a TLS/HTTP2 cuda ye
(`tls.peet.ws`, `chrome_120`):

| Client | JA4 (TLS) | Wekî Chrome xuya dike? |
| --- | --- | --- |
| `requests` / `httpx` | `t13d1812h1_…` | ✗ OpenSSL, HTTP/1.1 |
| gakido `tls_backend="stdlib"` | `t13d3112h2_…` | ✗ HTTP/2 baş e, TLS hîn OpenSSL e |
| **gakido (xwecihî)** | **`t13d1516h2_8daaf6152771_02713d6af862`** | ✓ bi Chrome 120 a rastîn re yek e |

Rêbaza tevahî û encamên HTTP/2 (Akamai): [benchmark](docs/antibot-benchmark.md).

> Lihevanîna şopa tiliyan astengkirina li ser bingeha şopa tiliyan a TLS/HTTPê
> têk dibe. Ew pirsgirêkên JavaScriptê (Cloudflare managed challenge, Turnstile)
> **çareser nake**: ji bo wan gerokeke rastîn pêwîst e.

Ji bo profîlên Chromium rêza extensionên TLSê li her girêdanê bi rasthatinî tê
guhertin, wekî Chrome dike: ji ber vê yekê hasha JA3 di navbera daxwazan de
diguhere, lê JA4 (ku bi rêzê ve ne girêdayî ye) wekî xwe dimîne. Firefox/Safari
rêza xwe ya extensionan a sabît diparêzin.

Backend vebijarkî ye: dema pirtûkxane ne bi pakêtê re hatibe û ne jî hatibe
avakirin, `tls_backend="auto"` bêdeng vedigere riya tenê Pythonê.

### WebSocket
```python
from gakido.websocket import WebSocket

ws = WebSocket.connect("echo.websocket.events", 443, "/", headers=[], tls=True)
ws.send_text("hello")
op, payload = ws.recv()
print(payload.decode(errors="ignore"))
ws.close()
```

### Proxy

gakido ji bo clientên sync û async proxyên HTTP, SOCKS5 û SOCKS5H piştgirî dike.

```python
from gakido import Client, AsyncClient

# Sync client with HTTP or SOCKS5 proxy
c = Client()
r = c.get("http://httpbin.org/ip", proxy="http://127.0.0.1:8080")
r = c.get("http://httpbin.org/ip", proxy="socks5://127.0.0.1:1080")
r = c.get("http://httpbin.org/ip", proxy="socks5h://user:pass@127.0.0.1:1080")  # proxy resolves hostname
print(r.text)

# Async client with proxy pool
async_client = AsyncClient(proxy_pool=[
    "http://proxy1:8080",
    "socks5://proxy2:1080",
    "socks5h://user:pass@proxy3:1080",
])
r = await async_client.get("http://httpbin.org/ip")
print(r.text)
```

### Ceribandina ji nû ve bi Exponential Backoff

gakido ji bo clientên sync û async ceribandina ji nû ve ya mîhengbar bi exponential backoff piştgirî dike.

```python
from gakido import Client, AsyncClient
import time

# Sync client with retry
client = Client(
    max_retries=3,           # Up to 3 retry attempts (4 total attempts)
    retry_base_delay=0.5,    # Start with 0.5s delay
    retry_max_delay=30.0,    # Cap delay at 30s
    retry_jitter=True,       # Add random jitter to avoid thundering herd
)
try:
    resp = client.get("http://flaky.example.com")
except Exception as e:
    print(f"Failed after retries: {e}")

# Async client with retry
async_client = AsyncClient(
    max_retries=2,
    retry_base_delay=1.0,
    retry_jitter=False,  # Predictable delays for testing
)
resp = await async_client.get("http://api.example.com")

# Retryable status codes (by default): 408, 429, 500, 502, 503, 504, 507, 511
# Retryable exceptions (by default): ConnectionError, TimeoutError, OSError

See [Retry Documentation](docs/retry.md) for detailed information about retry options and best practices.
```

### HTTP/3 (QUIC) ji bo Cloudflare/CDN
```python
import asyncio
from gakido import AsyncClient, is_http3_available

async def main():
    print(f"HTTP/3 available: {is_http3_available()}")

    async with AsyncClient(
        impersonate="chrome_120",
        http3=True,           # Enable HTTP/3
        http3_fallback=True,  # Fall back to H1/H2 if H3 fails
    ) as c:
        r = await c.get("https://cloudflare.com/cdn-cgi/trace")
        print(f"HTTP/{r.http_version}: {r.status_code}")

asyncio.run(main())
```

### Not
- `force_http1=False` pêşdanasîn e, ji ber vê yekê ALPN wekî gerokeke rastîn li ser HTTP/2 li hev dike; ji bo sînorkirina bi HTTP/1.1 `force_http1=True` diyar bike. SETTINGSên HTTP/2, WINDOW_UPDATE ya asta girêdanê û rêza pseudo-headeran ji aliyê profîla teqlîdkirî ve têne birêvebirin da ku bi şopa tiliyan a "Akamai" ya gerokê re li hev bên.
- `http3=True` ji bo armancên lihevhatî HTTP/3 (QUIC) çalak dike (`pip install gakido[h3]` pêwîst e).
- `auto_decompress=True` pêşdanasîn e: Accept-Encodinga profîlê (gzip, deflate, br) bi kar tîne û bersivan bi xweber vedike.
- Ji bo neçalakkirina pêçandinê û wergirtina bersivên xav `auto_decompress=False` diyar bike.
- Backenda TLS ya xwecihî (`tls_backend="auto"`) HTTPSê bi rê ve dibe; `http://` ya bê şîfrekirin riya girêdanê ya tenê Pythonê bi kar tîne.
