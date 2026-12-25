from __future__ import annotations

import asyncio
import http.cookiejar
import json
import os
import secrets
import shlex
import sys
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, quote, urljoin, urlsplit, urlunsplit

import httpx

from .session_io import rotate, load
from bs4 import BeautifulSoup

BASE = "https://oc.sjtu.edu.cn"
# Confirmed by live Canvas Files API redirects. Download-only, cookie-free.
DOWNLOAD_HOSTS = {"s3.jcloud.sjtu.edu.cn"}
MAX_BYTES = 40 * 1024 * 1024
ROOTS = {
    "courses": ("全部可见课程（含历史课程）", "/api/v1/courses", "course", {}),
    "profile": ("我的个人资料", "/api/v1/users/self/profile", "profile", {}),
    "conversations": ("站内信", "/api/v1/conversations", "conversation", {}),
    "calendar": (
        "我的日历",
        "/api/v1/calendar_events",
        "event",
        {"all_events": "true"},
    ),
    "notifications": (
        "账户公告",
        "/api/v1/accounts/self/account_notifications",
        "notice",
        {},
    ),
    "activity": ("活动流", "/api/v1/users/self/activity_stream", "activity", {}),
    "groups": ("我的小组", "/api/v1/users/self/groups", "group", {}),
    "files": ("我的文件", "/api/v1/users/self/files", "file", {}),
    "planner": ("学习计划", "/api/v1/planner/items", "planner", {}),
    "todos": ("待办", "/api/v1/users/self/todo", "todo", {}),
    "settings": ("我的设置（只读）", "/api/v1/users/self/settings", "settings", {}),
    "notification_preferences": (
        "通知偏好",
        "/api/v1/users/self/communication_channels",
        "channel",
        {},
    ),
}
COURSE_SECTIONS = {
    "modules": ("课程模块", "modules", "module", {}),
    "pages": ("课程页面", "pages", "page", {}),
    "announcements": (
        "公告",
        "discussion_topics",
        "discussion",
        {"only_announcements": "true"},
    ),
    "discussions": ("讨论", "discussion_topics", "discussion", {}),
    "assignments": (
        "作业",
        "assignments",
        "assignment",
        {"include[]": ["submission", "rubric_assessment"]},
    ),
    "quizzes": ("已开放测验信息", "quizzes", "quiz", {}),
    "files": ("课程文件", "files", "file", {}),
    "grades": ("我的成绩与反馈", "enrollments", "enrollment", {"user_id": "self"}),
    "submissions": (
        "我的提交记录",
        "students/submissions",
        "submission",
        {
            "student_ids[]": "self",
            "include[]": ["submission_comments", "submission_history"],
        },
    ),
    "external_tools": ("外部教学工具", "external_tools", "external", {}),
    "tabs": ("课程导航与外部入口", "tabs", "tab", {}),
    "syllabus": ("课程大纲", "", "course", {"include[]": "syllabus_body"}),
}
SAFE_QUERY_DROP = {
    "access_token",
    "token",
    "verifier",
    "signature",
    "auth",
    "authorization",
}
SESSION_ERRORS = {"login_required", "invalid_session"}


def now() -> str:
    return datetime.now(UTC).isoformat()


def state_dir():
    from common import STATE

    path = STATE / "canvas"
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return path


class CanvasError(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)

    def details(self) -> dict[str, str]:
        if self.code in SESSION_ERRORS:
            from common import BIN

            command = BIN + " login canvas"
            return {
                "code": self.code,
                "message": (
                    f"{self.message} 请在运行插件的电脑上打开终端，执行 `{command}`，"
                    "然后在专用窗口手动完成 jAccount 登录。登录成功后窗口会自动关闭，请回到对话告诉我重试。"
                ),
                "reauth_command": command,
            }
        return {"code": self.code, "message": self.message}


def public_url(url: str) -> str:
    """Never expose signed download URLs or query credentials to the model."""
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def text_html(value: str) -> str:
    soup = BeautifulSoup(value, "html.parser")
    for x in soup(["script", "style", "noscript", "form", "input"]):
        x.decompose()
    return soup.get_text("\n", strip=True)


@dataclass
class Resource:
    kind: str
    title: str
    path: str
    url: str
    params: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    context: str = ""


class Canvas:
    def __init__(self, directory: Path | None = None, transport=None):
        self.directory = directory or state_dir()
        self.auth_file = self.directory / "session.json"
        self.resources: OrderedDict[str, Resource] = OrderedDict()
        self.cursors: dict[str, tuple[float, str, dict]] = {}
        self.client = httpx.AsyncClient(
            transport=transport, timeout=25, follow_redirects=False, trust_env=False
        )
        self.session_mtime = -1
        self.lock = asyncio.Lock()
        self.allowed_hosts = {urlsplit(BASE).hostname}
        self.browser_hosts: set[str] = set()
        config = self.directory / "domains.json"
        if config.exists():
            self.browser_hosts.update(
                json.loads(config.read_text(encoding="utf-8")).get("hosts", [])
            )
        self.started = now()
        self._recordings = None

    def recording_adapter(self):
        if self._recordings is None:
            from .recordings import RecordingAdapter

            self._recordings = RecordingAdapter(self)
        return self._recordings

    async def close(self):
        if self._recordings is not None:
            await self._recordings.close()
        await self.client.aclose()

    def register(self, r: Resource) -> str:
        # Resource handles are session-local; credentials/URLs cannot be supplied by a remote caller.
        for key, existing in self.resources.items():
            if (existing.kind, existing.path, existing.params, existing.context) == (
                r.kind,
                r.path,
                r.params,
                r.context,
            ):
                if not r.path and existing.data != r.data:
                    continue
                existing.data = r.data or existing.data
                return key
        key = "resource_" + secrets.token_urlsafe(16)
        self.resources[key] = r
        if len(self.resources) > 10000:
            self.resources.popitem(last=False)
        return key

    def resource(self, key: str) -> Resource:
        if key.startswith("sjtu-"):
            from .recordings import descriptor

            resource = descriptor(key)
            if resource is not None:
                return resource
        if key not in self.resources:
            raise CanvasError(
                "unknown_resource",
                "资源标识已过期或不属于本次服务；请重新 browse/search。",
            )
        return self.resources[key]

    def cursor(self, action: str, payload: dict) -> str:
        t = time.monotonic()
        self.cursors = {k: v for k, v in self.cursors.items() if t - v[0] < 1800}
        if len(self.cursors) >= 1000:
            del self.cursors[next(iter(self.cursors))]
        key = "cursor_" + secrets.token_urlsafe(20)
        self.cursors[key] = (t, action, payload)
        return key

    def resume(self, key: str, action: str) -> dict:
        item = self.cursors.get(key)
        if not item or item[1] != action or time.monotonic() - item[0] > 1800:
            raise CanvasError(
                "invalid_cursor", "分页标识无效或已超过 30 分钟；请重新查询。"
            )
        return item[2].copy()

    def load_session(self):
        if not self.auth_file.exists():
            raise CanvasError("login_required", "尚未保存 Canvas 登录会话。")
        mtime = self.auth_file.stat().st_mtime_ns
        if mtime == self.session_mtime:
            return
        try:
            data = load(self.auth_file)
            self.client.cookies.clear()
            for c in data.get("cookies", []):
                # Only Canvas cookies are loaded into the API client. jAccount cookies stay local.
                if c["domain"].lstrip(".") != "oc.sjtu.edu.cn":
                    continue
                cookie = http.cookiejar.Cookie(
                    0,
                    c["name"],
                    c["value"],
                    None,
                    False,
                    c["domain"],
                    c["domain"].startswith("."),
                    c["domain"].startswith("."),
                    c.get("path", "/"),
                    True,
                    c.get("secure", True),
                    int(c["expires"]) if c.get("expires", -1) > 0 else None,
                    False,
                    None,
                    None,
                    {},
                    False,
                )
                self.client.cookies.jar.set_cookie(cookie)
            self.session_mtime = mtime
        except Exception:
            raise CanvasError(
                "invalid_session", "本机 Canvas 登录会话不可用。"
            ) from None

    def checked_url(self, path: str, *, external=False) -> str:
        url = urljoin(BASE, path)
        p = urlsplit(url)
        hosts = self.allowed_hosts | (
            (self.browser_hosts | DOWNLOAD_HOSTS) if external else set()
        )
        if (
            p.scheme != "https"
            or p.hostname not in hosts
            or p.port not in (443, None)
            or p.username
            or p.password
        ):
            raise CanvasError(
                "domain_not_allowed",
                "此资源域名尚未在本机确认。请使用 allow-domain 添加精确教学域名。",
            )
        return url

    async def request(self, path: str, params: dict | None = None, *, binary=False):
        """Read-only GET transport. Redirects checked BEFORE issuing the next request."""
        self.load_session()
        url = self.checked_url(path, external=binary)
        for redirect in range(6):
            target_host = urlsplit(url).hostname
            # A separate cookie-free client for non-Canvas origins prevents credential forwarding.
            client = (
                self.client
                if target_host == "oc.sjtu.edu.cn"
                else httpx.AsyncClient(
                    timeout=25, follow_redirects=False, trust_env=False
                )
            )
            try:
                for attempt in range(3):
                    try:
                        async with client.stream(
                            "GET",
                            url,
                            params=params,
                            headers={
                                "Accept": "application/json" if not binary else "*/*"
                            },
                        ) as response:
                            if response.status_code == 429:
                                if attempt == 2:
                                    raise CanvasError(
                                        "rate_limited",
                                        "Canvas 限流，请稍后使用相同分页标识重试。",
                                    )
                                try:
                                    delay = float(
                                        response.headers.get("retry-after", "1")
                                    )
                                except ValueError:
                                    delay = 1
                                await asyncio.sleep(min(max(delay, 0.1), 5))
                                continue
                            if response.status_code in (301, 302, 303, 307, 308):
                                next_url = urljoin(
                                    url, response.headers.get("location", "")
                                )
                                destination = urlsplit(next_url)
                                login_page = destination.path.startswith("/login")
                                if client is self.client and (
                                    destination.hostname == "jaccount.sjtu.edu.cn"
                                    or (
                                        destination.hostname in self.allowed_hosts
                                        and login_page
                                    )
                                ):
                                    raise CanvasError(
                                        "login_required", "Canvas 登录已过期。"
                                    )
                                if login_page:
                                    raise CanvasError(
                                        "forbidden", "外部资源要求单独授权。"
                                    )
                                url = self.checked_url(next_url, external=binary)
                                params = None
                                break
                            if response.status_code == 401:
                                if client is self.client:
                                    raise CanvasError(
                                        "login_required", "Canvas 登录已失效。"
                                    )
                                raise CanvasError("forbidden", "外部资源拒绝访问。")
                            if response.status_code == 403:
                                raise CanvasError(
                                    "forbidden",
                                    "当前账号无权读取此项，或学校未开放该接口。",
                                )
                            if response.status_code == 404:
                                raise CanvasError(
                                    "not_found", "资源不存在、未开放或已移除。"
                                )
                            if response.status_code >= 400:
                                raise CanvasError(
                                    "upstream_error",
                                    f"Canvas 返回 HTTP {response.status_code}。",
                                )
                            body = bytearray()
                            async for part in response.aiter_bytes():
                                body.extend(part)
                                if len(body) > MAX_BYTES:
                                    raise CanvasError(
                                        "too_large",
                                        "单项资源超过 40 MiB；未下载完整，请在原网站查看。",
                                    )
                            result = httpx.Response(
                                response.status_code,
                                headers={
                                    k: v
                                    for k, v in response.headers.items()
                                    if k.lower()
                                    not in ("content-encoding", "content-length")
                                },
                                content=bytes(body),
                                request=response.request,
                            )
                            if not binary and "text/html" in result.headers.get(
                                "content-type", ""
                            ):
                                raise CanvasError(
                                    "invalid_response",
                                    "Canvas API 返回了网页，无法验证此次读取。",
                                )
                            if (
                                client is self.client
                                and response.is_success
                                and "set-cookie" in response.headers
                            ):
                                try:
                                    self.session_mtime = rotate(
                                        self.auth_file,
                                        self.session_mtime,
                                        self.client.cookies.jar,
                                    )
                                except (OSError, ValueError, KeyError, TypeError):
                                    self.session_mtime = -1
                                    raise CanvasError(
                                        "session_io", "无法保存 Canvas 会话更新。"
                                    ) from None
                            return result
                    except httpx.HTTPError:
                        raise CanvasError(
                            "network_error",
                            "无法连接学校网站；请检查校园网络或 VPN 后重试。",
                        ) from None
                else:
                    raise CanvasError("rate_limited", "Canvas 限流，请稍后重试。")
            finally:
                if client is not self.client:
                    await client.aclose()
        raise CanvasError("redirect_limit", "资源跳转次数过多。")

    async def api(self, path: str, params: dict | None = None):
        r = await self.request(path, params)
        try:
            return r.json(), r
        except ValueError:
            raise CanvasError(
                "invalid_response", "学校接口未返回可解析的 JSON。"
            ) from None

    def envelope(self, **values):
        return {
            "source_url": BASE,
            "read_at": now(),
            "completeness": "complete",
            **values,
        }

    def section(self, name, path, kind, params=None, context=""):
        key = self.register(
            Resource(
                "collection",
                name,
                path,
                BASE + path,
                params or {},
                {"item_kind": kind},
                context,
            )
        )
        return {
            "resource_id": key,
            "title": name,
            "kind": "collection",
            "source_url": public_url(BASE + path),
        }

    def sections(self, parent: str | None = None):
        if parent is None:
            return [
                self.section(title, path, kind, params)
                for title, path, kind, params in ROOTS.values()
            ]
        r = self.resource(parent)
        if r.kind in ("course", "group"):
            sections = (
                COURSE_SECTIONS
                if r.kind == "course"
                else {
                    k: v
                    for k, v in COURSE_SECTIONS.items()
                    if k in ("pages", "announcements", "discussions", "files")
                }
            )
            prefix = f"/api/v1/{'courses' if r.kind == 'course' else 'groups'}/{r.data['id']}"
            items = [
                self.section(
                    title,
                    prefix + ("/" + suffix if suffix else ""),
                    kind,
                    params,
                    prefix,
                )
                for title, suffix, kind, params in sections.values()
            ]
            if r.kind == "course":
                from .recordings import entry, resource_id

                items.append(
                    entry(
                        resource_id("recording-tools", r.data["id"]),
                        "课堂录制与字幕（新版）",
                    )
                )
            return items
        if r.kind == "recording":
            from .recordings import entry, resource_id

            return [
                entry(
                    resource_id(
                        "captions",
                        r.data["course_id"],
                        r.data["tool_id"],
                        r.data["recording_id"],
                    ),
                    "已有字幕／文字稿",
                    caption_status="not_checked",
                    read_hint="read_file(start,count) 返回带起止时间的结构化字幕段。",
                )
            ]
        if r.kind == "module":
            return [
                self.section(
                    "模块项目", r.path + "/items", "module_item", context=r.context
                )
            ]
        if r.kind == "quiz":
            return [
                self.section(
                    "账号已可见的测验题目",
                    r.path + "/questions",
                    "question",
                    context=r.context,
                )
            ]
        if r.kind == "channel":
            return [
                self.section(
                    "通知偏好", r.path + "/notification_preferences", "preference"
                )
            ]
        return []

    def item(self, data: dict, kind: str, context: str = "") -> dict:
        ident = data.get("id", "")
        title = str(
            data.get("name")
            or data.get("title")
            or data.get("subject")
            or data.get("display_name")
            or data.get("notification")
            or f"{kind} {ident}"
        )
        path = ""
        if kind in ("course", "group"):
            path = f"/api/v1/{'courses' if kind == 'course' else 'groups'}/{ident}"
        elif kind == "conversation":
            path = f"/api/v1/conversations/{ident}"
        elif kind == "file":
            path = f"/api/v1/files/{ident}"
        elif kind in ("module", "assignment", "quiz", "discussion", "page"):
            suffix = {
                "module": "modules",
                "assignment": "assignments",
                "quiz": "quizzes",
                "discussion": "discussion_topics",
                "page": "pages",
            }[kind]
            slug = quote(
                str(data.get("url", ident) if kind == "page" else ident), safe=""
            )
            path = f"{context}/{suffix}/{slug}"
        elif kind == "submission":
            path = f"{context}/assignments/{data.get('assignment_id')}/submissions/self"
        elif kind == "channel":
            path = f"/api/v1/users/self/communication_channels/{ident}"
        if kind == "module_item":
            mapped = {
                "Page": "page",
                "File": "file",
                "Assignment": "assignment",
                "Quiz": "quiz",
                "Discussion": "discussion",
            }.get(data.get("type"))
            if mapped:
                return self.item(
                    {
                        **data,
                        "id": data.get("content_id", ident),
                        "url": data.get("page_url", ""),
                    },
                    mapped,
                    context,
                )
        url = data.get("html_url") or BASE + path
        if kind == "file":
            url = f"{BASE}/files/{ident}"
        params = {"auto_mark_as_read": "false"} if kind == "conversation" else {}
        if kind == "course":
            params = {"include[]": "syllabus_body"}
        if kind == "submission":
            params = {
                "include[]": [
                    "submission_comments",
                    "submission_history",
                    "rubric_assessment",
                ]
            }
        key = self.register(
            Resource(kind, title, path, public_url(url), params, data, context)
        )
        return {
            "resource_id": key,
            "title": title,
            "kind": kind,
            "source_url": public_url(url),
        }

    async def browse(
        self, parent: str | None = None, cursor: str | None = None, limit: int = 30
    ):
        limit = max(1, min(limit, 100))
        if cursor:
            payload = self.resume(cursor, "browse")
            parent, next_path = payload["parent"], payload["next"]
            if payload.get("recordings"):
                limit = payload["limit"]
        else:
            next_path = None
        if parent is not None and self.resource(parent).kind in (
            "recording_tools",
            "recording_collection",
            "recording",
            "captions",
        ):
            return await self.recording_adapter().browse(parent, next_path or 1, limit)
        if parent is None or self.resource(parent).kind != "collection":
            return self.envelope(
                items=self.sections(parent),
                next_cursor=None,
                completeness="unverified",
                catalog_only=True,
                scope="本地导航菜单。此调用未读取 Canvas 数据，也未验证登录。请用 status 检查登录，再读取具体栏目。",
            )
        resource = self.resource(parent)
        path = next_path or resource.path
        params = None if next_path else {**resource.params, "per_page": limit}
        data, response = await self.api(path, params)
        kind = resource.data["item_kind"]
        if not isinstance(data, list):
            data = data.get("notification_preferences", [data])
        items = [
            self.item(d, kind, resource.context) for d in data if isinstance(d, dict)
        ]
        next_url = response.links.get("next", {}).get("url")
        if next_url:
            self.checked_url(next_url)
        next_cursor = (
            self.cursor("browse", {"parent": parent, "next": next_url})
            if next_url
            else None
        )
        return self.envelope(
            source_url=public_url(str(response.url)),
            items=items,
            next_cursor=next_cursor,
            completeness="partial" if next_cursor else "complete",
            scope="仅当前栏目；complete 表示本次列表已到末页，不代表整个账号已读取。",
        )

    def sanitize(self, data):
        if isinstance(data, dict):
            result = {}
            for key, value in data.items():
                if key.lower() in {
                    "access_token",
                    "token",
                    "password",
                    "cookie",
                    "secret",
                    "integration_id",
                    "lti_context_id",
                    "uuid",
                    "verifier",
                    "signature",
                    "api_key",
                    "client_secret",
                    "consumer_key",
                    "shared_secret",
                    "csrf_token",
                    "_csrf_token",
                    "authenticity_token",
                }:
                    continue
                # Download URL is never an output; use read_file with the opaque handle.
                if isinstance(value, str) and value.startswith(("https://", "http://")):
                    result[key] = public_url(value)
                else:
                    result[key] = self.sanitize(value)
            return result
        if isinstance(data, list):
            return [self.sanitize(v) for v in data]
        if isinstance(data, str):
            return text_html(data) if "<" in data and ">" in data else data
        return data

    def extract_links(self, data, context="") -> list[dict]:
        links = []

        def walk(x):
            if isinstance(x, dict):
                if (
                    x.get("id")
                    and (x.get("filename") or x.get("display_name"))
                    and x.get("url")
                ):
                    links.append(self.item(x, "file", context))
                for k, v in x.items():
                    if k in (
                        "body",
                        "description",
                        "syllabus_body",
                        "message",
                    ) and isinstance(v, str):
                        soup = BeautifulSoup(v, "html.parser")
                        for el in soup.select(
                            "a[href],img[src],iframe[src],track[src],video[src],audio[src]"
                        ):
                            target = urljoin(BASE, el.get("href") or el.get("src"))
                            p = urlsplit(target)
                            if p.scheme != "https" or p.username or p.password:
                                continue
                            import re

                            file_match = re.search(
                                r"/(?:courses/\d+/)?files/(\d+)(?:/|$)", p.path
                            )
                            if p.hostname == "oc.sjtu.edu.cn" and file_match:
                                links.append(
                                    self.item(
                                        {
                                            "id": int(file_match[1]),
                                            "display_name": el.get_text(strip=True)
                                            or f"附件 {file_match[1]}",
                                        },
                                        "file",
                                        context,
                                    )
                                )
                                continue
                            # Signed/executable launch links are not registered for automatic traversal.
                            if any(
                                k.lower() in SAFE_QUERY_DROP
                                or k.lower().startswith("x-amz-")
                                for k, _ in parse_qsl(p.query)
                            ):
                                continue
                            kind = "image" if el.name == "img" else "web"
                            title = (
                                el.get_text(strip=True)
                                or el.get("alt")
                                or p.path.split("/")[-1]
                                or p.hostname
                            )
                            resource_id = self.register(
                                Resource(
                                    kind,
                                    title,
                                    target,
                                    public_url(target),
                                    context=context,
                                )
                            )
                            links.append(
                                {
                                    "resource_id": resource_id,
                                    "title": title,
                                    "kind": kind,
                                    "source_url": public_url(target),
                                    "domain_confirmation_required": p.hostname
                                    not in self.allowed_hosts | self.browser_hosts,
                                }
                            )
                    else:
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)

        walk(data)
        # Preserve all discovered handles. fetch's segmented text is independent of this navigation list.
        return list({x["resource_id"]: x for x in links}.values())

    async def content(self, r: Resource):
        if r.kind in (
            "recording_tools",
            "recording_collection",
            "recording",
            "captions",
        ):
            return await self.recording_adapter().content(r)
        if r.kind in ("web", "image"):
            if r.kind == "image":
                return {"message": "请使用 read_image 获取此图片。"}, []
            return await self.web_content(r)
        if r.kind == "collection":
            return {"message": "使用 browse 读取此栏目。"}, []
        if not r.path or r.kind == "channel":
            data = r.data
        else:
            data, _ = await self.api(r.path, r.params)
        if r.kind == "discussion" and r.path:
            try:
                view, _ = await self.api(r.path + "/view")
                data = {**data, "discussion_view": view}
            except CanvasError as e:
                data = {**data, "discussion_view_error": e.details()}
        if r.kind == "file":
            r.data = data
        # Navigation/external tools are entries to discover, never auto-launched.
        if r.kind in ("tab", "external", "module_item"):
            target = data.get("html_url") or data.get("url") or data.get("external_url")
            if target:
                data = {**data, "body": f'<a href="{target}">打开教学入口</a>'}
        return self.sanitize(data), self.extract_links(data, r.context)

    async def fetch(self, resource_id: str, offset=0, length=12000):
        r = self.resource(resource_id)
        data, links = await self.content(r)
        body = json.dumps(data, ensure_ascii=False, indent=2)
        offset, length = max(0, offset), max(1, min(length, 30000))
        end = min(len(body), offset + length)
        nested_error = isinstance(data, dict) and bool(
            data.get("discussion_view_error")
        )
        partial_source = (
            isinstance(data, dict) and data.get("completeness") == "partial"
        )
        return self.envelope(
            source_url=r.url,
            resource_id=resource_id,
            title=r.title,
            text=body[offset:end],
            offset=offset,
            next_offset=end if end < len(body) else None,
            total_characters=len(body),
            links=links,
            sections=self.sections(resource_id),
            completeness="partial"
            if end < len(body) or nested_error or partial_source
            else "complete",
        )

    async def web_content(self, r: Resource):
        from .recordings import descriptor, launch_ids, resource_id

        ids = launch_ids(r.path)
        if ids:
            key = resource_id("recordings", *ids)
            return await self.recording_adapter().content(descriptor(key))
        url = self.checked_url(r.path, external=True)
        self.load_session()
        # Browser rendering is deliberately isolated from the normal login profile.
        # Block non-GET requests and unconfirmed hosts, including page scripts' requests.
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True, args=["--disable-dev-shm-usage"]
            )
            try:
                context = await browser.new_context(
                    storage_state=load(self.auth_file), service_workers="block"
                )
                allowed = self.allowed_hosts | self.browser_hosts

                async def route(req):
                    u = urlsplit(req.request.url)
                    if (
                        req.request.method not in ("GET", "HEAD")
                        or req.request.resource_type in ("media", "font", "image")
                        or u.scheme != "https"
                        or u.hostname not in allowed
                    ):
                        await req.abort()
                    else:
                        await req.continue_()

                await context.route("**/*", route)
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                destination = urlsplit(page.url)
                if "/login" in destination.path:
                    if destination.hostname in self.allowed_hosts:
                        raise CanvasError("login_required", "Canvas 页面要求重新登录。")
                    raise CanvasError("forbidden", "外部教学平台需要单独授权。")
                html = await page.content()
                return {
                    "page_text": text_html(html),
                    "note": "已阻止写请求；需要 LTI POST 登录的入口可能无法展开。",
                }, self.extract_links({"body": html}, r.context)
            finally:
                await browser.close()

    async def search(
        self,
        query: str,
        parent: str | None = None,
        cursor: str | None = None,
        budget=15,
    ):
        if not query.strip():
            raise CanvasError("invalid_query", "请输入搜索关键词。")
        budget = max(1, min(budget, 25))
        if cursor:
            work = self.resume(cursor, "search")
            if work["query"] != query:
                raise CanvasError("invalid_cursor", "搜索词已改变，请开始新的查询。")
        else:
            collection_kinds = ("collection", "recording_tools", "recording_collection")
            recording_scope = parent is not None and self.resource(parent).kind in (
                *collection_kinds[1:],
                "recording",
                "captions",
            )
            roots = (
                self.sections(parent)
                if parent is None or self.resource(parent).kind not in collection_kinds
                else [{"resource_id": parent}]
            )
            if parent is not None and self.resource(parent).kind == "captions":
                roots = [{"resource_id": parent}]
            if not recording_scope:
                roots = [x for x in roots if x.get("kind") != "recording_tools"]
            work = {
                "query": query,
                "queue": [{"id": x["resource_id"], "cursor": None} for x in roots],
                "scanned": 0,
                "errors": [],
                "collections": [],
                "visited": [],
                "recording_scope": recording_scope,
                "external_platforms_searched": False,
                "recording_captions_searched": False,
            }
        # Never mutate a saved continuation in place: retrying the cursor is deterministic in coverage.
        work = json.loads(json.dumps(work))
        matches = []
        requests = 0
        blocked = None
        while work["queue"] and requests < budget:
            task = work["queue"].pop(0)
            resource = self.resource(task["id"])
            requests += 1
            try:
                if resource.kind in (
                    "collection",
                    "recording_tools",
                    "recording_collection",
                ):
                    result = await self.browse(task["id"], task["cursor"], 30)
                    if resource.kind == "recording_collection":
                        work["external_platforms_searched"] = True
                    label = resource.title
                    if label not in work["collections"]:
                        work["collections"].append(label)
                    # Traverse current page's items before continuing the next collection page.
                    children = [
                        {"id": x["resource_id"], "cursor": None}
                        for x in result["items"]
                    ]
                    if result["next_cursor"]:
                        children.append(
                            {"id": task["id"], "cursor": result["next_cursor"]}
                        )
                    work["queue"] = children + work["queue"]
                else:
                    if task["id"] in work["visited"]:
                        continue
                    data, _ = await self.content(resource)
                    if resource.kind in ("recording", "captions"):
                        work["external_platforms_searched"] = True
                    if resource.kind == "captions":
                        work["recording_captions_searched"] = True
                    work["visited"].append(task["id"])
                    text = json.dumps(data, ensure_ascii=False)
                    work["scanned"] += 1
                    pos = text.casefold().find(query.casefold())
                    if pos >= 0:
                        caption_hits = {}
                        if resource.kind == "captions":
                            hits = [
                                {"index": i, **segment}
                                for i, segment in enumerate(data.get("segments", []))
                                if query.casefold() in segment["text"].casefold()
                            ]
                            caption_hits = {
                                "matching_segments": hits[:5],
                                "matching_segments_total": len(hits),
                                "read_hint": "使用 read_file(resource_id,start=字幕 index,count=...) 读取命中附近字幕。",
                            }
                        matches.append(
                            {
                                "resource_id": task["id"],
                                "title": resource.title,
                                "source_url": resource.url,
                                "snippet": text[max(0, pos - 120) : pos + 400],
                                **caption_hits,
                            }
                        )
                    if resource.kind in ("course", "group", "module", "recording"):
                        work["queue"] = [
                            {"id": x["resource_id"], "cursor": None}
                            for x in self.sections(task["id"])
                            if work.get("recording_scope")
                            or x.get("kind") != "recording_tools"
                        ] + work["queue"]
            except CanvasError as e:
                error = {"title": resource.title, **e.details()}
                if e.code in (
                    *SESSION_ERRORS,
                    "rate_limited",
                    "network_error",
                    "recording_network_error",
                    "recording_auth_failed",
                ):
                    work["queue"].insert(0, task)
                    blocked = error
                    break
                work["errors"].append(error)
        next_cursor = self.cursor("search", work) if work["queue"] else None
        errors = work["errors"] + ([blocked] if blocked else [])
        completeness = "partial" if next_cursor or errors else "complete"
        if blocked and not work["scanned"]:
            completeness = "unavailable"
        return self.envelope(
            matches=matches,
            next_cursor=next_cursor,
            completeness=completeness,
            **({"error": blocked} if blocked else {}),
            coverage={
                "scanned_resources": work["scanned"],
                "visited_collections": work["collections"],
                "pending_tasks": len(work["queue"]),
                "errors": errors,
                "attachment_bodies_searched": False,
                "external_platforms_searched": work["external_platforms_searched"],
                "recording_captions_searched": work["recording_captions_searched"],
                "note": "检索当前指定录制范围的元数据及已有字幕；附件正文、其他外部平台不在范围。"
                if work.get("recording_scope")
                else "仅检索已列出资源的正文和元数据；附件正文、图片、录制字幕及未开放内容不在此次搜索范围。",
            },
        )

    async def file_bytes(self, resource_id: str):
        r = self.resource(resource_id)
        if r.kind == "file":
            metadata, _ = await self.api(r.path)
            target = metadata.get("url")
            if not target:
                raise CanvasError("unavailable", "文件没有可用的下载入口。")
            filename = (
                metadata.get("filename") or metadata.get("display_name") or "file"
            )
        elif r.kind == "image":
            target, filename = r.path, "image"
        else:
            raise CanvasError(
                "wrong_resource_type",
                "请使用 browse/fetch 返回的 file 或 image 资源标识。",
            )
        response = await self.request(target, binary=True)
        if "text/html" in response.headers.get("content-type", ""):
            raise CanvasError(
                "invalid_response", "文件入口返回了网页，无法确认下载结果。"
            )
        return response.content, filename, r

    async def status(self):
        try:
            profile, _ = await self.api("/api/v1/users/self/profile")
            if not isinstance(profile, dict) or not profile.get("id"):
                raise CanvasError(
                    "invalid_response",
                    "Canvas 个人资料接口未返回账号标识，无法验证登录。",
                )
            return self.envelope(
                authenticated=True,
                user={"id": profile.get("id"), "name": profile.get("name")},
                server_started=self.started,
                access="read_only",
                coverage="未执行全账号扫描；请 browse 查看栏目，逐项核实支持情况。",
            )
        except CanvasError as e:
            return self.envelope(
                authenticated=False,
                server_started=self.started,
                access="read_only",
                completeness="unverified",
                **e.details(),
            )
