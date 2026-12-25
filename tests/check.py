import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import os
import sys

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
from sjtu_canvas.session_io import load
import httpx
import mcp.types as mt
from sjtu_canvas.core import Canvas
from sjtu_canvas.session_io import login_save

import gateway as g
import login


def fake(value):
    return {
        "name": "session",
        "value": value,
        "path": "/",
        "domain": "oc.sjtu.edu.cn",
        "secure": True,
        "httpOnly": True,
        "sameSite": "Lax",
        "expires": -1,
    }


class Rotation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.path = self.base / "session.json"
        login_save(self.path, {"cookies": [fake("initial")], "origins": []})

    def client(self, handler):
        c = Canvas(self.base, httpx.MockTransport(handler))
        self.addAsyncCleanup(c.close)
        return c

    async def test_restart(self):
        def first(req):
            return httpx.Response(
                200,
                json={"id": 1},
                headers={"set-cookie": "session=next; Path=/; Secure; HttpOnly"},
            )

        def second(req):
            return httpx.Response(
                200 if req.headers.get("cookie") == "session=next" else 401,
                json={"id": 1},
            )

        self.assertTrue((await self.client(first).status())["authenticated"])
        self.assertTrue((await self.client(second).status())["authenticated"])
        if os.name != "nt":
            self.assertEqual(0o600, self.path.stat().st_mode & 0o777)
        self.assertEqual("Lax", load(self.path)["cookies"][0]["sameSite"])

    async def test_older_response_cannot_replace_login(self):
        def handler(req):
            login_save(self.path, {"cookies": [fake("fresh")]})
            return httpx.Response(
                200,
                json={"id": 1},
                headers={"set-cookie": "session=stale; Path=/; Secure"},
            )

        await self.client(handler).status()
        self.assertEqual(load(self.path)["cookies"][0]["value"], "fresh")

    async def test_deletion(self):
        def handler(req):
            return httpx.Response(
                200,
                json={"id": 1},
                headers={"set-cookie": "session=gone; Max-Age=0; Path=/"},
            )

        await self.client(handler).status()
        self.assertEqual(load(self.path)["cookies"], [])

    async def test_foreign_domain_excluded(self):
        def handler(req):
            return httpx.Response(
                200,
                json={"id": 1},
                headers=[
                    ("set-cookie", "other=no; Domain=.sjtu.edu.cn; Path=/"),
                    ("set-cookie", "session=next; Path=/; Secure"),
                ],
            )

        await self.client(handler).status()
        self.assertEqual([c["name"] for c in load(self.path)["cookies"]], ["session"])

    async def test_denied_does_not_persist(self):
        def handler(req):
            return httpx.Response(403, headers={"set-cookie": "session=bad; Path=/"})

        result = await self.client(handler).status()
        self.assertEqual(result["code"], "forbidden")
        self.assertEqual(load(self.path)["cookies"][0]["value"], "initial")


class Gateway(unittest.IsolatedAsyncioTestCase):
    async def test_inventory(self):
        inventory = await g.tools()
        self.assertEqual(len({t.name for t in inventory}), 25)
        self.assertTrue(
            all(
                t.annotations.readOnlyHint and not t.annotations.destructiveHint
                for t in inventory
            )
        )
        self.assertEqual(set(g.ROUTES), set(g.SCHEMAS))
        self.assertFalse(
            any(s in g.ROUTES for s in ["login", "serve", "jw_login", "tunnel-run"])
        )

    async def test_one_retry_and_preserve_cursor(self):
        a = g.answer(
            {
                "error": {"code": "login_required", "reauth_command": "placeholder"},
                "next_cursor": "same",
            }
        )
        w = AsyncMock()
        w.call.return_value = a
        with (
            patch.dict(g.workers, canvas=w),
            patch.object(g, "recover", AsyncMock(return_value=True)),
        ):
            result = await g.dispatch(
                "canvas", "search", {"query": "q", "cursor": "same"}
            )
            self.assertEqual(w.call.await_count, 2)
            self.assertEqual(w.call.await_args_list[0], w.call.await_args_list[1])
            self.assertEqual(g.unpack(result)["next_cursor"], "same")
            self.assertTrue(
                g.unpack(result)["error"]["reauth_command"].endswith("login canvas")
            )

    async def test_success_retry_jw(self):
        w = AsyncMock()
        w.call.side_effect = [
            g.answer({"error": "auth_required", "reauth_command": "placeholder"}),
            g.answer({"ok": True}),
        ]
        with (
            patch.dict(g.workers, jw=w),
            patch.object(g, "recover", AsyncMock(return_value=True)),
        ):
            result = await g.dispatch("jw", "jw_catalog", {})
            self.assertTrue(g.unpack(result)["ok"])

    async def test_denied_no_auth(self):
        with patch.object(g, "recover", AsyncMock()) as recover:
            w = AsyncMock()
            w.call.return_value = g.answer({"error": {"code": "forbidden"}})
            with patch.dict(g.workers, canvas=w):
                await g.dispatch("canvas", "fetch", {})
            recover.assert_not_awaited()

    async def test_image_passthrough(self):
        img = mt.ImageContent(type="image", mimeType="image/png", data="YWJj")
        resp = mt.CallToolResult(content=[img])
        w = AsyncMock()
        w.call.return_value = resp
        with patch.dict(g.workers, canvas=w):
            self.assertEqual(
                (
                    await g.dispatch("canvas", "read_image", {"resource_id": "r"})
                ).content,
                [img],
            )

    async def test_silent_is_opt_in(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(g, "STATE", Path(tmp)),
            patch.object(asyncio, "create_subprocess_exec") as start,
        ):
            self.assertFalse(await g.recover("canvas"))
            start.assert_not_called()

    async def test_timed_caption_passthrough(self):
        resp = g.answer(
            {"segments": [{"start": 2.2, "end": 3.8, "text": "test"}], "next_start": 1}
        )
        w = AsyncMock()
        w.call.return_value = resp
        with patch.dict(g.workers, canvas=w):
            self.assertIs(
                await g.dispatch("canvas", "read_file", {"resource_id": "cap"}), resp
            )


class Login(unittest.TestCase):
    def test_domain_boundaries(self):
        self.assertFalse(
            login.allowed("https://oc.sjtu.edu.cn.example.org/login", "canvas")
        )
        self.assertFalse(login.allowed("https://i.sjtu.edu.cn/", "canvas"))
        self.assertFalse(login.allowed("http://jaccount.sjtu.edu.cn/", "jw"))
        self.assertTrue(login.allowed("https://jaccount.sjtu.edu.cn/", "canvas"))
        jar = [
            fake("dummy"),
            dict(fake("dummy"), domain=".jaccount.sjtu.edu.cn"),
            dict(fake("dummy"), domain=login.SSO, expires=1),
        ]
        self.assertEqual(len(login.filtered(jar, login.SSO)), 1)

    def test_joint_login_uses_only_sso_and_is_ephemeral(self):
        ctx1, ctx2 = MagicMock(), MagicMock()
        ctx1.cookies.return_value = [fake("dummy"), dict(fake("sso"), domain=login.SSO)]
        ctx2.cookies.return_value = []
        p = MagicMock()
        browser = p.return_value.__enter__.return_value.chromium.launch.return_value
        browser.new_context.side_effect = [ctx1, ctx2]
        with (
            patch("builtins.print"),
            tempfile.TemporaryDirectory() as tmp,
            patch.object(login, "FLAG", Path(tmp) / "remember"),
            patch.object(login, "lock"),
            patch.object(login, "secret") as vault,
            patch("playwright.sync_api.sync_playwright", p),
            patch.object(login, "navigate", return_value=True),
        ):
            self.assertTrue(login.attempt(["canvas", "jw"]))
            vault.assert_not_called()
            ctx1.add_cookies.assert_not_called()
            self.assertEqual(
                [c["domain"] for c in ctx2.add_cookies.call_args.args[0]], [login.SSO]
            )

    def test_site_consent(self):
        with (
            patch("builtins.print"),
            tempfile.TemporaryDirectory() as tmp,
            patch.object(login, "FLAG", Path(tmp) / "remember"),
            patch.object(login, "lock"),
            patch.object(
                login,
                "secret",
                return_value=json.dumps(
                    {"cookies": [dict(fake("sso"), domain=login.SSO)], "sites": ["jw"]}
                ),
            ),
            patch("playwright.sync_api.sync_playwright") as p,
        ):
            login.FLAG.touch()
            self.assertFalse(login.attempt(["canvas"], silent=True))
            p.assert_not_called()


class BrowserFlow(unittest.TestCase):
    def test_remote_write_guard(self):
        for method, path, ok in [
            ("POST", "/api/v1/courses/1/assignments", False),
            ("DELETE", "/login", False),
            ("GET", "/login", True),
        ]:
            req = SimpleNamespace(method=method, url="https://oc.sjtu.edu.cn" + path)
            self.assertEqual(login.can_request(req, "canvas", True), ok)

    @unittest.skipIf(os.environ.get("SJTU_SKIP_BROWSER") == "1", "browser unavailable")
    def test_headless_local_fixture(self):
        # All browser requests are intercepted and fulfilled in memory.
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, channel="chromium")
            try:
                ctx = b.new_context(service_workers="block")

                def fixture(route):
                    url = route.request.url
                    if url == "https://oc.sjtu.edu.cn/":
                        route.fulfill(
                            content_type="text/html",
                            body='<a href="/login/openid_connect" style="width:0;display:inline-block"></a>',
                        )
                    elif url == "https://oc.sjtu.edu.cn/login/openid_connect":
                        route.fulfill(content_type="text/html", body="<p>ok</p>")
                    else:
                        route.abort()

                ctx.route("**/*", fixture)
                with (
                    patch.object(login, "save_site") as save,
                    patch.object(
                        login,
                        "check",
                        side_effect=lambda c, s: c.pages[0].url.endswith(
                            "/login/openid_connect"
                        ),
                    ),
                ):
                    self.assertTrue(login.navigate(ctx, "canvas", True))
                    save.assert_called_once()
            finally:
                b.close()


class ConcurrentRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_sites_queue_and_shared_request_retries(self):
        active = set()
        attempts = []
        entered = asyncio.Event()
        failures = {
            "canvas": g.answer({"code": "login_required", "reauth_command": "demo"}),
            "jw": g.answer({"error": "auth_required", "reauth_command": "demo"}),
        }

        async def recover(site):
            if active:
                raise AssertionError("overlapping SSO recoveries")
            active.add(site)
            attempts.append(site)
            await entered.wait()
            active.remove(site)
            return True

        cv, jw = AsyncMock(), AsyncMock()
        cv.call.side_effect = [
            failures["canvas"],
            failures["canvas"],
            g.answer({"ok": True}),
            g.answer({"ok": True}),
        ]
        jw.call.side_effect = [failures["jw"], g.answer({"ok": True})]
        with (
            patch.dict(g.workers, canvas=cv, jw=jw),
            patch.object(g, "recover", side_effect=recover),
            patch.object(g, "_recovery_lock", asyncio.Lock()),
        ):
            calls = [
                asyncio.create_task(g.dispatch(k, n, {}))
                for k, n in [
                    ("canvas", "status"),
                    ("jw", "jw_catalog"),
                    ("canvas", "status"),
                ]
            ]
            await asyncio.sleep(0)
            entered.set()
            results = await asyncio.gather(*calls)
        self.assertEqual(attempts, ["canvas", "jw"])
        self.assertTrue(all(g.unpack(r).get("ok") for r in results))


class LocalMCP(unittest.IsolatedAsyncioTestCase):
    async def test_attachment(self):
        from shuiyuan_readonly.extract import extract

        out = await extract(
            b"test-fixture", kind="file", filename="x.txt", mime="text/plain"
        )
        self.assertIn("test-fixture", str(out))

    async def test_private_fixture(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as tmp:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-X", "utf8", "-B", str(APP / "cli.py"), "serve"],
                env={
                    "HOME": tmp,
                    "LOCALAPPDATA": tmp,
                    "XDG_STATE_HOME": tmp,
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent",
                },
            )
            async with stdio_client(params) as pipes, ClientSession(*pipes) as session:
                await session.initialize()
                self.assertEqual(25, len((await session.list_tools()).tools))
                result = await session.call_tool("canvas_status", {})
                self.assertEqual(g.unpack(result)["code"], "login_required")
                self.assertTrue(
                    g.unpack(result)["reauth_command"].endswith("login canvas")
                )
                for name, args in [
                    ("login", {}),
                    ("canvas_status", {"command": "test"}),
                    ("sjtu_course_context", {"course": "https://example.org"}),
                ]:
                    self.assertTrue((await session.call_tool(name, args)).isError)


if __name__ == "__main__":
    unittest.main()
