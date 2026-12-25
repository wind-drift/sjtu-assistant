import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit, urlunsplit

from .auth import SITE
from .errors import ReaderError
from .policy import HOST, Policy

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".svg"}


def public_link(url):
    """Never return query signatures, credentials or private CDN paths to the model."""
    try:
        part = urlsplit(url)
        if part.scheme not in {"http", "https"} or part.username or part.password:
            return None
        if part.hostname == HOST:
            return urlunsplit(("https", HOST, part.path, "", ""))
        return urlunsplit((part.scheme, part.netloc, part.path, "", ""))
    except ValueError:
        return None


def clean_text(text):
    # Source text may itself display a presigned URL; remove its query as well.
    return re.sub(
        r"https?://[^\s<>\"']+", lambda m: public_link(m[0]) or "[链接已隐藏]", text
    )


class ForumHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.resources, self.links = [], [], []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {
            "script",
            "style",
            "iframe",
            "object",
            "form",
            "template",
            "noscript",
        }:
            self.hidden += 1
        if self.hidden:
            return
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "blockquote", "pre"}:
            self.parts.append("\n")
        if tag == "img":
            src = (
                attrs.get("data-orig-src") or attrs.get("data-src") or attrs.get("src")
            )
            if src:
                self.resources.append((src, "image"))
        if tag == "a" and attrs.get("href"):
            href = attrs["href"]
            suffix = PurePosixPath(urlsplit(href).path).suffix.lower()
            kind = (
                "image"
                if suffix in IMAGE_SUFFIXES or "lightbox" in attrs.get("class", "")
                else "file"
            )
            self.resources.append((href, kind))
            self.links.append(href)

    def handle_endtag(self, tag):
        if (
            tag
            in {"script", "style", "iframe", "object", "form", "template", "noscript"}
            and self.hidden
        ):
            self.hidden -= 1
        if not self.hidden and tag in {"p", "div", "li", "tr", "blockquote", "pre"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    @property
    def text(self):
        return clean_text(re.sub(r"\n{3,}", "\n\n", "".join(self.parts)).strip())


@dataclass
class Resource:
    url: str
    source_url: str
    filename: str
    kind: str
    created: float


class Registry:
    def __init__(self, policy: Policy):
        self.policy = policy
        self.items = OrderedDict()

    def add(self, raw_url, source_url, kind):
        url = urljoin(SITE + "/", raw_url)
        try:
            self.policy.check("GET", url, "asset")
        except ReaderError:
            return None
        for key, value in self.items.items():
            if (
                value.url == url
                and value.source_url == source_url
                and value.kind == kind
            ):
                return self.describe(key, value)
        key = "resource:" + secrets.token_urlsafe(18)
        value = Resource(
            url,
            source_url,
            PurePosixPath(urlsplit(url).path).name[:200],
            kind,
            time.monotonic(),
        )
        self.items[key] = value
        while len(self.items) > 1024:
            self.items.popitem(last=False)
        return self.describe(key, value)

    @staticmethod
    def describe(key, value):
        # Only expose the forum source, never the fetched storage URL/signature.
        return {
            "resource_id": key,
            "kind": value.kind,
            "filename": value.filename,
            "source_url": value.source_url,
        }

    def get(self, key, kind):
        item = self.items.get(key)
        if not item or time.monotonic() - item.created > 3600:
            raise ReaderError(
                "resource_expired", "资源标识不存在或已过期；请先重新读取原帖。"
            )
        if item.kind != kind:
            raise ReaderError("resource_type", "资源类型与读取工具不匹配。")
        return item


def parse_html(html, source_url, registry):
    parser = ForumHTML()
    try:
        parser.feed(html[:2_000_000])
    except (ValueError, RecursionError):
        raise ReaderError("invalid_html", "页面内容无法安全解析。") from None
    resources, links, unavailable = [], [], []
    seen = set()
    for raw, kind in parser.resources[:200]:
        if (raw, kind) in seen:
            continue
        seen.add((raw, kind))
        entry = registry.add(raw, source_url, kind)
        if entry:
            resources.append(entry)
        else:
            try:
                full = urljoin(SITE + "/", raw)
                path = urlsplit(full)
                if path.hostname != HOST and kind == "image":
                    # The hostname is useful for local verification; do not expose the signed path.
                    unavailable.append(
                        {
                            "host": path.hostname,
                            "reason": "未配置为论坛存储域名或属于站外图片",
                        }
                    )
            except ValueError:
                pass
    resource_urls = {
        urljoin(SITE + "/", raw)
        for raw, _ in parser.resources
        if registry.policy and _ == "image"
    }
    for raw in parser.links[:200]:
        full = urljoin(SITE + "/", raw)
        if full in resource_urls:
            continue
        part = urlsplit(full)
        if part.hostname in registry.policy.cdn_hosts:
            continue
        link = public_link(full)
        if link and link not in links:
            links.append(link)
    return {
        "text": parser.text,
        "resources": resources,
        "links": links,
        "unavailable_resources": unavailable,
        "source_truncated": len(html) > 2_000_000,
    }
