import asyncio
import ipaddress
import json
import socket
import ssl
import time
from urllib.parse import urljoin

import certifi
import httpcore
import httpx

from .errors import ReaderError, blocked
from .policy import HOST, Policy, forum_url
from .state import CredentialStore, read_private

MAX_FILE = 20 * 1024 * 1024
MAX_JSON = 5 * 1024 * 1024
SYNTHETIC_NETWORKS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("2001:2::/48"),
)


class PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    """Resolve once and connect to that IP; TLS still verifies the original hostname.

    Prevents redirects and DNS rebinding from reaching a private/loopback network.
    HTTPX/httpcore versions are locked because the pool injection below uses their API.
    """

    def __init__(self, *, allow_synthetic=False):
        self.backend = httpcore.AnyIOBackend()
        self.allow_synthetic = allow_synthetic

    def allowed_address(self, address):
        ip = ipaddress.ip_address(address)
        if ip.is_global and not (
            ip.is_multicast or ip.is_reserved or ip.is_unspecified
        ):
            return True
        return self.allow_synthetic and any(
            ip in network for network in SYNTHETIC_NETWORKS
        )

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        if port != 443:
            raise blocked()
        records = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
        addresses = list(dict.fromkeys(record[4][0] for record in records))
        if not addresses or any(not self.allowed_address(addr) for addr in addresses):
            raise blocked("拒绝访问非公网地址。")
        last = None
        for address in addresses:
            try:
                return await self.backend.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        raise last or httpcore.ConnectError("Connection failed")

    async def connect_unix_socket(self, *args, **kwargs):
        raise blocked()

    async def sleep(self, seconds):
        await asyncio.sleep(seconds)


def public_transport(*, allow_synthetic=False):
    transport = httpx.AsyncHTTPTransport(retries=0)
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=ssl.create_default_context(cafile=certifi.where()),
        network_backend=PublicNetworkBackend(allow_synthetic=allow_synthetic),
        retries=0,
        max_connections=1,
    )
    return transport


class ForumClient:
    def __init__(self, *, credentials=None, policy=None, transport=None, interval=3.1):
        self.credentials = credentials
        config = read_private("config.json")
        self.policy = policy or Policy(config.get("cdn_hosts", []))
        self.allow_synthetic = config.get("network_profile", "public") == "fake-ip"
        self.transport = (
            transport  # Injected MockTransport is used only by offline tests.
        )
        self.interval = interval
        self._last = 0.0
        self._lock = asyncio.Lock()

    def _headers(self, host, purpose):
        headers = {
            "Accept": "application/json" if purpose in {"api", "identity"} else "*/*",
            "Accept-Encoding": "identity",
            "User-Agent": "ShuiyuanReadOnly/0.1",
        }
        if host != HOST:
            return headers
        credentials = (
            self.credentials
            if self.credentials is not None
            else CredentialStore().load()
        )
        mode = credentials.get("mode", "api")
        use_cookie = mode == "cookie-all" or (
            mode == "cookie-assets" and purpose == "asset"
        )
        if use_cookie:
            cookie = credentials.get("cookie_t")
            if not cookie:
                raise ReaderError("auth_required", "请在本机导入并启用 Cookie。")
            headers["Cookie"] = "_t=" + cookie
        else:
            if not credentials.get("api_key"):
                raise ReaderError(
                    "auth_required", "尚未授权；请在本机运行 auth start。"
                )
            headers["User-Api-Key"] = credentials["api_key"]
            headers["User-Api-Client-Id"] = credentials["client_id"]
        return headers

    async def get(self, url, *, purpose="api", max_bytes=MAX_FILE):
        # Validate before allocating a client or opening any socket.
        self.policy.check("GET", url, purpose)
        async with self._lock:
            wait = self.interval - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()
            try:
                async with asyncio.timeout(45):
                    return await self._get(url, purpose, max_bytes)
            except ReaderError:
                raise
            except (TimeoutError, httpx.TimeoutException):
                raise ReaderError("timeout", "读取超时；请稍后重试。") from None
            except (httpx.HTTPError, OSError):
                raise ReaderError("network_error", "无法建立安全的论坛连接。") from None

    async def _get(self, url, purpose, max_bytes):
        transport = self.transport or public_transport(
            allow_synthetic=self.allow_synthetic
        )
        async with httpx.AsyncClient(
            transport=transport, follow_redirects=False, timeout=15, trust_env=False
        ) as client:
            for _ in range(4):
                host = self.policy.check("GET", url, purpose)
                client.cookies.clear()  # Never retain Set-Cookie, especially across origins.
                async with client.stream(
                    "GET", url, headers=self._headers(host, purpose)
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        target = urljoin(url, response.headers.get("location", ""))
                        self.policy.check("GET", target, purpose)
                        url = target
                        continue
                    if response.status_code == 429:
                        retry = response.headers.get("retry-after", "")
                        raise ReaderError(
                            "rate_limited",
                            "论坛暂时限流；不会切换凭证绕过限流。",
                            retry_after=min(int(retry), 3600)
                            if retry.isdigit()
                            else 60,
                        )
                    if response.status_code in {401, 403}:
                        raise ReaderError(
                            "unauthorized"
                            if response.status_code == 401
                            else "forbidden",
                            "凭证失效或无权读取。请在本机检查；不会自动切换到 Cookie。",
                        )
                    if response.status_code == 404:
                        raise ReaderError(
                            "not_found", "内容不存在、已删除或对当前账号不可见。"
                        )
                    if not 200 <= response.status_code < 300:
                        raise ReaderError(
                            "http_error", f"论坛返回 HTTP {response.status_code}。"
                        )
                    size = response.headers.get("content-length", "")
                    if size.isdigit() and int(size) > max_bytes:
                        raise ReaderError("too_large", "内容超过允许的大小。")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > max_bytes:
                            raise ReaderError("too_large", "内容超过允许的大小。")
                    mime = (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .lower()
                    )
                    return bytes(data), mime
        raise ReaderError("redirect_limit", "重定向次数过多，已停止。")

    async def json(self, path, *, purpose="api"):
        data, mime = await self.get(
            forum_url(path), purpose=purpose, max_bytes=MAX_JSON
        )
        if mime not in {"application/json", "application/problem+json"}:
            raise ReaderError(
                "login_or_invalid_response", "未获得论坛 JSON；可能需要重新登录。"
            )
        try:
            result = json.loads(data)
        except ValueError:
            raise ReaderError("invalid_response", "论坛返回内容无法解析。") from None
        if not isinstance(result, dict):
            raise ReaderError("invalid_response", "论坛返回结构不受支持。")
        return result
