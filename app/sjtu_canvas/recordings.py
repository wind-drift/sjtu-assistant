"""Course-scoped SJTU recording adapter using Canvas-issued LTI and read-only APIs.

Only two new-platform auth POSTs are possible here; the legacy tool is retired.
No browser/player, watch tracking, media URL API, ASR or arbitrary HTTP proxy.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from .captions import normalize
from .core import BASE, CanvasError, Resource

ORIGIN = "https://v.sjtu.edu.cn"
API = ORIGIN + "/jy-application-resourcemanage"
INIT = ORIGIN + "/jy-lti-adapter/lti/canvas/oidc/login-initiation/canvas-record"
CALLBACK = ORIGIN + "/jy-lti-adapter/lti/canvas/launch/canvas-record"
OLD = "https://courses.sjtu.edu.cn/lti/launch"
ID_PATTERN = re.compile(
    r"sjtu-(recording-tools|recordings|recording|captions):v1:([1-9]\d{0,9})(?::([1-9]\d{0,9}))?(?::([1-9]\d{0,15}))?\Z"
)
KINDS = {
    "recording-tools": "recording_tools",
    "recordings": "recording_collection",
    "recording": "recording",
    "captions": "captions",
}


def launch_url(course: int, tool: int) -> str:
    return f"{BASE}/courses/{course}/external_tools/{tool}"


def launch_ids(url: str) -> tuple[int, int] | None:
    parsed = urlsplit(urljoin(BASE, url))
    match = re.fullmatch(r"/courses/([1-9]\d*)/external_tools/([1-9]\d*)", parsed.path)
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "oc.sjtu.edu.cn"
        or (query and query != {"display": ["borderless"]})
        or parsed.fragment
        or not match
    ):
        return None
    return tuple(map(int, match.groups()))


def resource_id(
    kind: str, course: int, tool: int | None = None, record: int | None = None
) -> str:
    value = (
        f"sjtu-{kind}:v1:{course}"
        + (f":{tool}" if tool else "")
        + (f":{record}" if record else "")
    )
    if not ID_PATTERN.fullmatch(value):
        raise CanvasError("unknown_resource", "录制资源标识无效。")
    return value


def descriptor(key: str) -> Resource | None:
    match = ID_PATTERN.fullmatch(key)
    if not match:
        return None
    kind, course, tool, record = match.groups()
    if (
        (kind == "recording-tools" and (tool or record))
        or (kind == "recordings" and (not tool or record))
        or (kind in ("recording", "captions") and (not tool or not record))
    ):
        return None
    data = {"course_id": int(course)}
    if tool:
        data["tool_id"] = int(tool)
    if record:
        data["recording_id"] = int(record)
    return Resource(
        KINDS[kind],
        {
            "recording-tools": "课堂录制与字幕",
            "recordings": "课堂录制列表",
            "recording": "课堂录制",
            "captions": "已有字幕／文字稿",
        }[kind],
        "",
        launch_url(int(course), int(tool)) if tool else f"{BASE}/courses/{course}",
        data=data,
    )


def entry(key: str, title: str, **extra) -> dict:
    r = descriptor(key)
    return {
        "resource_id": key,
        "title": title,
        "kind": r.kind,
        "source_url": r.url,
        **extra,
    }


def auth_form(html: str, source: str, expected: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    matches = [
        f
        for f in soup.select("form")
        if f.get("method", "get").lower() == "post"
        and urljoin(source, f.get("action", "")) == expected
    ]
    if len(matches) != 1:
        raise CanvasError(
            "lti_protocol_error",
            "未找到预期的学校 LTI 认证表单；未放开其他 POST 请求。",
        )
    fields = {}
    for el in matches[0].select("input[name]"):
        name = el["name"]
        if name in fields or len(fields) >= 128:
            raise CanvasError("lti_protocol_error", "LTI 表单字段异常。")
        fields[name] = el.get("value", "")
    return fields


@dataclass(repr=False)
class Session:
    client: httpx.AsyncClient
    teaching_class: int
    title: str
    expires: float


class RecordingAdapter:
    def __init__(self, canvas, transport=None):
        self.canvas = canvas
        self.transport = transport
        self.sessions: dict[tuple[int, int], Session] = {}
        self.lists: dict[tuple[int, int, int, int], tuple[float, dict]] = {}
        self.cues: dict[tuple[int, int, int], tuple[float, dict]] = {}
        self.auth_mtime = None

    async def close(self):
        for session in self.sessions.values():
            await session.client.aclose()
        self.sessions.clear()
        self.lists.clear()
        self.cues.clear()

    async def fresh(self):
        self.canvas.load_session()
        if self.auth_mtime != self.canvas.session_mtime:
            await self.close()
            self.auth_mtime = self.canvas.session_mtime

    async def exchange(
        self, client, method: str, url: str, *, fields=None, params=None
    ):
        """Every call is checked here; no caller-supplied URL or arbitrary POST endpoint."""
        p = urlsplit(url)
        allowed_posts = {INIT, CALLBACK}
        allowed_get = url.startswith(API + "/") and (
            p.path
            in {
                "/jy-application-resourcemanage/lms/launch-context",
                "/jy-application-resourcemanage/v1/subject_vod_list_new",
                "/jy-application-resourcemanage/v1/course_vod_subtitle_with_keyword",
            }
            or re.fullmatch(
                r"/jy-application-resourcemanage/v1/course/ai/translate/[1-9]\d*",
                p.path,
            )
        )
        if (
            p.scheme != "https"
            or p.username
            or p.password
            or p.port not in (None, 443)
            or p.fragment
            or p.query
            or not (
                (method == "POST" and url in allowed_posts)
                or (method == "GET" and allowed_get)
            )
        ):
            raise CanvasError(
                "recording_request_blocked",
                "此请求不属于录制平台允许的认证或只读接口。",
            )
        for attempt in range(3):
            try:
                async with client.stream(
                    method, url, data=fields, params=params
                ) as response:
                    if response.status_code == 429:
                        if attempt == 2:
                            raise CanvasError(
                                "rate_limited", "录制平台限流，请稍后重试。"
                            )
                        await asyncio.sleep(1 + attempt)
                        continue
                    if response.status_code in (401, 403):
                        code = (
                            "recording_auth_failed"
                            if response.status_code == 401
                            else "recording_forbidden"
                        )
                        raise CanvasError(
                            code,
                            f"录制平台拒绝访问（HTTP {response.status_code}）；尚不能判断是否存在字幕。",
                        )
                    if response.status_code >= 400:
                        raise CanvasError(
                            "recording_upstream_error",
                            f"录制平台返回 HTTP {response.status_code}；未将失败误报为没有字幕。",
                        )
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 8 * 1024 * 1024:
                            raise CanvasError(
                                "recording_response_too_large",
                                "录制平台元数据或字幕响应超过 8 MiB。",
                            )
                    headers = {
                        k: v
                        for k, v in response.headers.items()
                        if k.lower() not in ("content-encoding", "content-length")
                    }
                    return httpx.Response(
                        response.status_code,
                        headers=headers,
                        content=bytes(body),
                        request=response.request,
                    )
            except httpx.HTTPError:
                raise CanvasError(
                    "recording_network_error", "无法连接录制平台，请稍后重试。"
                ) from None

    async def api(self, session: Session, path: str, params=None):
        try:
            response = await self.exchange(
                session.client, "GET", API + path, params=params
            )
        except CanvasError as error:
            if error.code == "recording_auth_failed":
                session.expires = 0
            raise
        try:
            body = response.json()
        except ValueError:
            raise CanvasError(
                "recording_invalid_response",
                "录制平台未返回可解析的 JSON，可能需要重新认证。",
            ) from None
        if not isinstance(body, dict) or body.get("ok") is not True:
            raise CanvasError(
                "recording_api_rejected",
                "录制平台未确认请求成功；未将其误报为没有字幕。",
            )
        return body.get("data")

    async def session(self, course: int, tool: int) -> Session:
        await self.fresh()
        key = (course, tool)
        old = self.sessions.get(key)
        if old and old.expires > time.monotonic():
            return old
        if old:
            await old.client.aclose()
            del self.sessions[key]
        source = launch_url(course, tool)
        response = await self.canvas.request(source, binary=True)
        if urlsplit(str(response.url)).netloc != "oc.sjtu.edu.cn":
            raise CanvasError(
                "lti_protocol_error", "LTI 入口未由预期的 Canvas 来源返回。"
            )
        html = response.text
        client = httpx.AsyncClient(
            timeout=25,
            follow_redirects=False,
            trust_env=False,
            transport=self.transport,
        )
        try:
            # The user confirmed the old platform is retired. Never authenticate against it.
            if any(
                urljoin(source, f.get("action", "")) == OLD
                for f in BeautifulSoup(html, "html.parser").select("form")
            ):
                raise CanvasError(
                    "legacy_recording_retired",
                    "课堂视频旧版已停用，不再尝试认证；请使用新版入口。",
                )
            fields = auth_form(html, source, INIT)
            if (
                not all(
                    fields.get(k)
                    for k in ("iss", "client_id", "login_hint", "lti_message_hint")
                )
                or fields.get("target_link_uri") != INIT
            ):
                raise CanvasError("lti_protocol_error", "新版 LTI 登录参数异常。")
            initiated = await self.exchange(client, "POST", INIT, fields=fields)
            target = urljoin(INIT, initiated.headers.get("location", ""))
            p = urlsplit(target)
            query = parse_qs(p.query)
            if (
                initiated.status_code not in (302, 303)
                or p.scheme != "https"
                or p.netloc != "oc.sjtu.edu.cn"
                or p.path != "/api/lti/authorize_redirect"
                or query.get("redirect_uri") != [CALLBACK]
                or query.get("client_id") != [fields["client_id"]]
                or not query.get("state")
            ):
                raise CanvasError("lti_protocol_error", "LTI OIDC 跳转目标不符合预期。")
            # Canvas owns this request/cookie jar. Its signed form is forwarded verbatim to v.sjtu.
            authorized = await self.canvas.request(target, binary=True)
            if urlsplit(str(authorized.url)).path not in (
                "/api/lti/authorize_redirect",
                "/api/lti/authorize",
            ):
                raise CanvasError(
                    "lti_protocol_error", "Canvas 未返回预期的 OIDC 响应。"
                )
            callback = auth_form(authorized.text, str(authorized.url), CALLBACK)
            if (
                not callback.get("id_token")
                or callback.get("state") != query["state"][0]
                or set(callback) - {"id_token", "state", "utf8", "authenticity_token"}
            ):
                raise CanvasError(
                    "lti_protocol_error", "LTI OIDC state 或响应字段不匹配。"
                )
            launched = await self.exchange(client, "POST", CALLBACK, fields=callback)
            redirect = urlsplit(urljoin(CALLBACK, launched.headers.get("location", "")))
            if (
                launched.status_code not in (302, 303)
                or redirect.scheme != "https"
                or redirect.netloc != "v.sjtu.edu.cn"
                or redirect.path != "/jy-application-resourcemanage-ui/"
                or redirect.fragment.partition("?")[0] != "/lms/launch"
            ):
                raise CanvasError(
                    "lti_protocol_error", "录制平台没有返回预期的 LTI 登录结果。"
                )
            tokens = parse_qs(redirect.fragment.partition("?")[2]).get("jwt_token", [])
            if len(tokens) != 1 or not tokens[0]:
                raise CanvasError("recording_auth_failed", "录制平台未签发访问会话。")
            client.headers["jwt-token"] = tokens[0]
            pending = Session(client, 0, "", time.monotonic() + 600)
            context = await self.api(pending, "/lms/launch-context")
            if (
                not isinstance(context, dict)
                or not context.get("canvasRecord")
                or not isinstance(context.get("course"), dict)
            ):
                raise CanvasError(
                    "recording_context_mismatch", "LTI 会话没有当前 Canvas 录制上下文。"
                )
            teaching = context["course"].get("teachingClassId")
            if (
                not isinstance(teaching, int)
                or teaching <= 0
                or context["canvasRecord"].get("teachingClassId") != teaching
            ):
                raise CanvasError(
                    "recording_context_mismatch", "平台课程上下文不一致，已停止读取。"
                )
            pending.teaching_class = teaching
            pending.title = str(
                context["course"].get("externalCourseName") or "课堂录制"
            )
            self.sessions[key] = pending
            return pending
        except BaseException:
            await client.aclose()
            raise

    async def discover(self, course: int) -> dict:
        tabs, _ = await self.canvas.api(f"/api/v1/courses/{course}/tabs")
        items = []
        for tab in tabs:
            ids = launch_ids(tab.get("html_url", ""))
            if (
                ids
                and ids[0] == course
                and "旧版" not in str(tab.get("label", ""))
                and re.search(
                    r"课堂视频|课堂录制|录播|课堂实录", str(tab.get("label", ""))
                )
            ):
                items.append(
                    entry(
                        resource_id("recordings", *ids),
                        tab.get("label") or "课堂录制",
                        authentication="not_checked",
                    )
                )
        return self.canvas.envelope(
            items=items,
            next_cursor=None,
            source_url=f"{BASE}/courses/{course}",
            scope="当前课程导航中已开放的录制入口；认证与字幕存在性尚未检查。",
        )

    def metadata(self, row: dict, course: int, tool: int, title: str) -> dict:
        record = row["id"]
        start = row.get("courBeginTime")
        end = row.get("courEndTime")
        duration = None

        def iso(value):
            if not value:
                return None
            parsed = datetime.fromisoformat(str(value))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
            return parsed.astimezone(ZoneInfo("Asia/Shanghai")).isoformat()

        try:
            begin, finish = iso(start), iso(end)
            if begin and finish:
                duration = max(
                    0,
                    (
                        datetime.fromisoformat(finish) - datetime.fromisoformat(begin)
                    ).total_seconds(),
                )
        except ValueError:
            begin, finish = str(start) if start else None, str(end) if end else None
        name = str(
            row.get("courName") or row.get("subjName") or row.get("teclName") or title
        )
        return entry(
            resource_id("recording", course, tool, record),
            name + (f" · {start}" if start else ""),
            recording_id=record,
            recorded_at=begin,
            ended_at=finish,
            duration_seconds=duration,
            caption_status="not_checked",
            platform_reported_captions=row.get("courTransferFlag"),
            captions_resource_id=resource_id("captions", course, tool, record),
            metadata_source=API + "/v1/subject_vod_list_new",
            media_downloaded=False,
        )

    async def listing(self, course: int, tool: int, page=1, limit=30) -> dict:
        session = await self.session(course, tool)
        page, limit = max(1, int(page)), max(1, min(int(limit), 100))
        key = (course, tool, page, limit)
        cached = self.lists.get(key)
        if cached and time.monotonic() - cached[0] < 120:
            return cached[1]
        data = await self.api(
            session,
            "/v1/subject_vod_list_new",
            {
                "teclIds": session.teaching_class,
                "page.pageIndex": page,
                "page.pageSize": limit,
                "page.orders[0].asc": "false",
                "page.orders[0].field": "courBeginTime",
                "schoolOpenStatusFlag": "true",
            },
        )
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("records"), list)
            or not isinstance(data.get("rowCount"), int)
        ):
            raise CanvasError("recording_invalid_response", "录制列表结构不符合预期。")
        for row in data["records"]:
            if (
                not isinstance(row.get("id"), int)
                or row.get("teclId") != session.teaching_class
            ):
                raise CanvasError(
                    "recording_context_mismatch",
                    "录制列表包含非当前课程资源，已停止读取。",
                )
        result = {
            "rows": data["records"],
            "items": [
                self.metadata(row, course, tool, session.title)
                for row in data["records"]
            ],
            "total": data["rowCount"],
            "more": page * (data.get("pageSize") or limit) < data["rowCount"],
            "page_size": data.get("pageSize") or limit,
        }
        if result["more"] and not result["rows"]:
            raise CanvasError(
                "recording_invalid_response", "平台分页尚未结束却返回空页。"
            )
        self.lists[key] = (time.monotonic(), result)
        return result

    async def find(self, course: int, tool: int, record: int) -> tuple[dict, dict]:
        # Stable IDs are re-authorized by the current course's visible list on each session.
        for page in range(1, 101):
            result = await self.listing(course, tool, page, 100)
            for row, item in zip(result["rows"], result["items"]):
                if row["id"] == record:
                    return row, item
            if not result["more"]:
                break
        raise CanvasError(
            "recording_not_accessible",
            "当前课程可见列表中没有这节录制，未尝试读取其他课程的字幕。",
        )

    async def captions(self, course: int, tool: int, record: int) -> dict:
        row, metadata = await self.find(course, tool, record)
        cache = self.cues.get((course, tool, record))
        if cache and time.monotonic() - cache[0] < 120:
            return cache[1]
        session = await self.session(course, tool)
        path = "/v1/course_vod_subtitle_with_keyword"
        data = await self.api(session, path, {"courseId": record})
        if not isinstance(data, dict) or "courseTransferEsDtoList" not in data:
            raise CanvasError(
                "recording_invalid_response",
                "字幕接口返回结构无法识别，未判定为没有字幕。",
            )
        raw = data["courseTransferEsDtoList"]
        if raw is not None and not isinstance(raw, list):
            raise CanvasError("invalid_captions", "字幕接口返回了无法识别的字幕格式。")
        if not raw and row.get("courTransferFlag") is True:
            path = f"/v1/course/ai/translate/{record}"
            fallback = await self.api(session, path, {"useOriginal": "true"})
            raw = (
                fallback.get("beforeAssemblyList")
                if isinstance(fallback, dict)
                else None
            )
            if not isinstance(raw, list) or not raw:
                raise CanvasError(
                    "captions_unavailable",
                    "平台标记有字幕，但已授权字幕接口返回空；不能认定不存在。",
                )
        if raw:
            if any(
                str(x.get("courId", x.get("courseId", record))) != str(record)
                for x in raw
                if isinstance(x, dict)
            ):
                raise CanvasError(
                    "recording_context_mismatch", "字幕归属与当前录制不一致。"
                )
            segments = normalize(raw, "platform_json")
        else:
            segments = []
        source = (
            API
            + path
            + "?"
            + urlencode(
                {"courseId": record}
                if "with_keyword" in path
                else {"useOriginal": "true"}
            )
        )
        result = {
            "recording": {
                **metadata,
                "caption_status": "available" if segments else "absent",
            },
            "caption_status": "available" if segments else "absent",
            "source_format": "platform_json",
            "caption_source": source,
            "segments": segments,
            "total_segments": len(segments),
            "media_downloaded": False,
            "scope": "平台已有字幕；没有下载、播放视频，没有启动语音识别。",
        }
        self.cues[(course, tool, record)] = (time.monotonic(), result)
        return result

    async def browse(self, key: str, page=1, limit=30):
        r = descriptor(key)
        args = r.data
        if r.kind == "recording_tools":
            return await self.discover(args["course_id"])
        if r.kind == "recording_collection":
            result = await self.listing(args["course_id"], args["tool_id"], page, limit)
            cursor = (
                self.canvas.cursor(
                    "browse",
                    {
                        "parent": key,
                        "next": int(page) + 1,
                        "recordings": True,
                        "limit": result["page_size"],
                    },
                )
                if result["more"]
                else None
            )
            return self.canvas.envelope(
                source_url=r.url,
                items=result["items"],
                next_cursor=cursor,
                total=result["total"],
                completeness="partial" if cursor else "complete",
                media_downloaded=False,
            )
        if r.kind == "recording":
            _, metadata = await self.find(
                course=args["course_id"],
                tool=args["tool_id"],
                record=args["recording_id"],
            )
            return self.canvas.envelope(
                source_url=r.url,
                items=[
                    entry(
                        metadata["captions_resource_id"],
                        "已有字幕／文字稿",
                        caption_status="not_checked",
                        read_hint="fetch 读取全文分段；read_file(start,count) 按字幕段返回结构化时间与正文。",
                    )
                ],
                next_cursor=None,
            )
        return self.canvas.envelope(source_url=r.url, items=[], next_cursor=None)

    async def content(self, r: Resource):
        args = r.data
        if r.kind in ("recording_tools", "recording_collection"):
            result = await self.browse(
                resource_id("recording-tools", args["course_id"])
                if r.kind == "recording_tools"
                else resource_id("recordings", args["course_id"], args["tool_id"])
            )
            return result, result["items"]
        if r.kind == "recording":
            _, metadata = await self.find(
                args["course_id"], args["tool_id"], args["recording_id"]
            )
            links = (
                await self.browse(
                    resource_id(
                        "recording",
                        args["course_id"],
                        args["tool_id"],
                        args["recording_id"],
                    )
                )
            )["items"]
            return metadata, links
        return await self.captions(
            args["course_id"], args["tool_id"], args["recording_id"]
        ), []

    async def read_captions(self, key: str, start=0, count=3):
        r = descriptor(key)
        if not r or r.kind != "captions":
            raise CanvasError("wrong_resource_type", "此标识不是字幕资源。")
        data = await self.captions(
            r.data["course_id"], r.data["tool_id"], r.data["recording_id"]
        )
        start, count = max(0, int(start)), max(1, min(int(count), 200))
        segments = data["segments"][start : start + count]
        next_start = (
            start + len(segments)
            if start + len(segments) < data["total_segments"]
            else None
        )
        return self.canvas.envelope(
            source_url=r.url,
            resource_id=key,
            **{k: v for k, v in data.items() if k != "segments"},
            units=segments,
            segments=segments,
            total_units=data["total_segments"],
            next_start=next_start,
            completeness="partial" if next_start is not None else "complete",
        )
