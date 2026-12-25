"""Exact route policy; all network access must pass through this module."""

import ipaddress
import re
from urllib.parse import parse_qsl, unquote, urlsplit

from .auth import SITE
from .errors import ReaderError, blocked

HOST = "shuiyuan.sjtu.edu.cn"
PAGES = {"faq", "guidelines", "about", "tos", "privacy"}
ASSET_PREFIXES = ("/uploads/", "/secure-uploads/", "/user_avatar/", "/optimized/")


def canonical_url(url: str):
    if not isinstance(url, str) or len(url) > 8192 or any(ord(c) < 33 for c in url):
        raise blocked()
    try:
        part = urlsplit(url)
        if part.scheme != "https" or part.port not in (None, 443):
            raise ValueError()
        if part.username or part.password or part.fragment or "\\" in url:
            raise ValueError()
        host = part.hostname
        if not host or host != host.lower() or host.endswith("."):
            raise ValueError()
        if part.netloc.lower() not in (host, host + ":443"):
            raise ValueError()
        path = unquote(part.path, errors="strict")
        # Reject double encoding, path normalization ambiguities and encoded delimiters.
        if any(x in path for x in ("%", "\\", "?", "#", ";", "\x00", "//")):
            raise ValueError()
        if any(ord(c) < 32 or ord(c) == 127 for c in path):
            raise ValueError()
        if any(x in {".", ".."} for x in path.split("/")):
            raise ValueError()
        if re.search(r"%(?:2f|5c)", part.path, re.I):
            raise ValueError()
        return (
            host,
            path,
            parse_qsl(part.query, keep_blank_values=True, max_num_fields=100),
        )
    except (ValueError, UnicodeError):
        raise blocked() from None


def validate_cdn_host(host: str) -> str:
    host = host.strip().lower()
    if not re.fullmatch(
        r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
    ):
        raise blocked("请提供经过核验的存储域名，不接受 URL、IP、端口或通配符。")
    if host == HOST or host.endswith((".localhost", ".local", ".internal")):
        raise blocked()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return host
    raise blocked()


def validate_query(query: str) -> str:
    if not isinstance(query, str) or not query.strip() or len(query) > 500:
        raise blocked("搜索词长度必须为 1 到 500 个字符。")
    if any(ord(c) < 32 for c in query):
        raise blocked()
    # Discourse's default is regular topics. Reject every operator capable of switching to PMs.
    normalized = query.casefold()
    if re.search(
        r"(?:in\s*:\s*(?:personal|messages|all-pms)|(?:personal|group)_messages\s*:)",
        normalized,
    ):
        raise blocked("不支持私信或群组消息搜索。")
    # Only documented, content-oriented advanced filters are admitted.
    for field in re.findall(r"(?<!\S)(-?[a-z_][a-z0-9_-]*)\s*:", normalized):
        if field.lstrip("-") not in {
            "topic",
            "order",
            "in",
            "user",
            "category",
            "tags",
            "tag",
            "before",
            "after",
            "status",
            "min_posts",
            "max_posts",
            "min_views",
            "max_views",
            "with",
            "likes-min",
        }:
            raise blocked("包含不支持的搜索过滤条件。")
    return query.strip()


class Policy:
    def __init__(self, cdn_hosts=()):
        self.cdn_hosts = frozenset(validate_cdn_host(h) for h in cdn_hosts)

    def check(self, method: str, url: str, purpose: str = "api") -> str:
        if method != "GET":
            raise blocked("只允许指定接口的 GET 读取请求。")
        host, path, pairs = canonical_url(url)
        if purpose == "asset":
            if host == HOST:
                if not path.startswith(ASSET_PREFIXES):
                    raise blocked()
                if any(
                    k not in {"dl", "download"} or v not in {"0", "1", "true"}
                    for k, v in pairs
                ):
                    raise blocked()
            elif host not in self.cdn_hosts:
                raise ReaderError(
                    "unverified_storage",
                    "资源域名尚未核验；请在本地检查后配置。",
                    resource_host=validate_cdn_host(host),
                )
            return host
        if host != HOST:
            raise blocked()
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)) and not re.fullmatch(
            r"/t/[1-9][0-9]*/posts\.json", path
        ):
            raise blocked()
        params = dict(pairs)
        if purpose == "page":
            if path.strip("/") not in PAGES or pairs:
                raise blocked()
            return host
        if purpose == "identity":
            if path != "/session/current.json" or pairs:
                raise blocked()
            return host
        if purpose != "api":
            raise blocked()
        if path == "/search.json":
            if set(params) != {"q"}:
                raise blocked()
            validate_query(params["q"])
        elif path == "/latest.json" or re.fullmatch(r"/c/[1-9][0-9]*\.json", path):
            self._integers(params, {"page"}, low=0, high=1000)
        elif re.fullmatch(r"/t/[1-9][0-9]*\.json", path):
            self._integers(params, {"page"}, low=1, high=1000)
        elif re.fullmatch(r"/t/[1-9][0-9]*/[1-9][0-9]*\.json", path):
            if pairs:
                raise blocked()
        elif re.fullmatch(r"/t/[1-9][0-9]*/posts\.json", path):
            if len(pairs) > 20 or any(
                k != "post_ids[]" or not re.fullmatch(r"[1-9][0-9]{0,12}", v)
                for k, v in pairs
            ):
                raise blocked()
        elif path == "/categories.json":
            if pairs:
                raise blocked()
        else:
            raise blocked()
        return host

    @staticmethod
    def _integers(params, allowed, low, high):
        if not set(params) <= allowed:
            raise blocked()
        if any(
            not re.fullmatch(r"[0-9]{1,5}", v) or not low <= int(v) <= high
            for v in params.values()
        ):
            raise blocked()


def forum_url(path: str) -> str:
    return SITE + path
