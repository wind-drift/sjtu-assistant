"""Interactive desktop login or one bounded SSO attempt. No password handling."""

import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from common import JW, STATE, lock, write, secret

SSO = "jaccount.sjtu.edu.cn"
HOSTS = {"canvas": "oc.sjtu.edu.cn", "jw": "i.sjtu.edu.cn"}
FLAG = STATE / "remember"


def filtered(cookies, host):
    return [
        dict(c, domain=host, secure=True)
        for c in cookies
        if c["domain"].lstrip(".") == host
        and (c.get("expires", -1) == -1 or c["expires"] > time.time())
    ]


def forget():
    with lock("login"):
        FLAG.unlink(missing_ok=True)
        secret("sso", clear=True)
    print("已关闭自动恢复并删除统一登录缓存。各站现有授权仍保留。")


def allowed(url, site):
    u = urlsplit(url)
    return u.scheme == "https" and u.netloc in (HOSTS[site], SSO)


def check(ctx, site):
    base = "https://" + HOSTS[site]
    path = (
        "/api/v1/users/self/profile"
        if site == "canvas"
        else "/xtgl/index_initMenu.html"
    )
    r = ctx.request.get(base + path, timeout=5000, max_redirects=0)
    try:
        if r.status != 200:
            return False
        if site == "canvas":
            return "json" in r.headers.get("content-type", "") and bool(
                r.json().get("id")
            )
        html = r.text()
        links = json.loads((JW.parent / "links.json").read_text(encoding="utf-8"))
        return "jaccountlogin" not in html and any(
            a in html and b in html for a, b in links.values()
        )
    finally:
        r.dispose()


def save_site(ctx, site):
    host = HOSTS[site]
    storage = ctx.storage_state()
    cookies = filtered(storage["cookies"], host)
    if not cookies:
        raise ValueError("no business session")
    if site == "canvas":
        from sjtu_canvas.core import state_dir
        from sjtu_canvas.session_io import login_save

        login_save(
            state_dir() / "session.json",
            {
                "cookies": cookies,
                "origins": [
                    o for o in storage["origins"] if o["origin"] == "https://" + host
                ],
            },
        )
    else:
        # Reuse the existing adapter's keyring binding and cookie policy.
        sys.path.insert(0, str(JW.parent))
        try:
            import auth

            jar = auth.portal_only(ctx.cookies(["https://" + host + "/"]))
            if not jar:
                raise ValueError("no portal cookie")
            auth.vault(auth.SESSION, json.dumps(jar))
        finally:
            sys.path.pop(0)


def can_request(req, site, silent):
    if allowed(req.url, site):
        if req.method in {"GET", "HEAD", "OPTIONS"}:
            return True
        # Interactive authentication may require form posts. Silent mode never fills a form.
        if req.method != "POST":
            return False
        u = urlsplit(req.url)
        if u.hostname == SSO:
            return not silent
        return (
            u.path.startswith(("/login/", "/saml/", "/auth/"))
            or u.path == "/jaccountlogin"
        )
    return (
        not silent
        and not req.is_navigation_request()
        and req.method == "GET"
        and req.resource_type in ("image", "stylesheet", "font")
        and urlsplit(req.url).scheme == "https"
        and (urlsplit(req.url).hostname or "").endswith(".sjtu.edu.cn")
    )


def navigate(ctx, site, silent):
    from playwright.sync_api import Error

    page = ctx.new_page()
    page.set_default_timeout(1500)
    page.goto(
        "https://" + HOSTS[site] + ("/jaccountlogin" if site == "jw" else "/"),
        wait_until="commit",
        timeout=9000 if silent else 35000,
    )
    deadline = time.monotonic() + (13 if silent else 420)
    clicked = False
    while time.monotonic() < deadline and ctx.pages:
        for tab in list(ctx.pages):
            u = urlsplit(tab.url)
            if u.netloc != HOSTS[site] or u.scheme != "https":
                continue
            try:
                if (
                    site == "canvas"
                    and not clicked
                    and u.path in ("/login/canvas", "/login", "/")
                ):
                    # The SJTU OpenID link is image-only and may have zero width
                    # without its icons. Follow its verified first-party HTTPS target.
                    for a in tab.locator('a[href*="/login/openid_connect"]').all()[:4]:
                        dest = a.evaluate("(a)=>a.href")
                        target = urlsplit(dest)
                        if (
                            target.scheme == "https"
                            and target.netloc == HOSTS["canvas"]
                            and target.path == "/login/openid_connect"
                        ):
                            clicked = True
                            tab.goto(dest, wait_until="commit", timeout=9000)
                            break
                if (site == "canvas" or u.path.startswith("/xtgl/index")) and check(
                    ctx, site
                ):
                    save_site(ctx, site)
                    return True
            except Error:
                continue
        if ctx.pages:
            ctx.pages[-1].wait_for_timeout(1700)
    return False


def attempt(sites, *, silent=False, remember=False):
    from playwright.sync_api import sync_playwright

    with lock("login", nonblocking=True):
        if silent and not FLAG.exists():
            return False
        keep = remember or FLAG.exists()
        initial = json.loads(secret("sso") or "{}") if keep else {}
        cookies = filtered(initial.get("cookies", []), SSO)
        enabled = set(initial.get("sites", []))
        if silent and (not cookies or not set(sites) <= enabled):
            return False
        if silent:
            stamp = STATE / ("last-" + sites[0])
            if stamp.exists() and time.time() - stamp.stat().st_mtime < 90:
                return False
            stamp.touch(mode=0o600)
        elif keep:
            print(
                "已启用会话复用，仅为本机已授权站点恢复登录。可在菜单选 11 关闭。",
                flush=True,
            )
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=silent, channel="chromium")
            success = True
            try:
                for site in sites:
                    if not silent:
                        print(
                            "请在专用浏览器中完成 "
                            + site
                            + " 登录，勿将凭证发到聊天。",
                            flush=True,
                        )
                    ctx = browser.new_context(
                        locale="zh-CN", accept_downloads=False, service_workers="block"
                    )
                    try:
                        # Each context has only SSO cookies and one site. No daily browser profile.
                        if cookies:
                            ctx.add_cookies(cookies)

                        def guard(route):  # noqa: B023
                            if can_request(route.request, site, silent):  # noqa: B023
                                route.continue_()
                            else:
                                route.abort()

                        ctx.route("**/*", guard)
                        try:
                            done = navigate(ctx, site, silent)
                        except Exception:
                            if not silent:
                                print(site + " 登录窗口已关闭或无法载入，未完成验证。")
                            success = False
                            continue
                        if not done:
                            success = False
                            if not silent:
                                print(site + " 未完成认证。")
                            continue
                        cookies = filtered(ctx.cookies(), SSO)
                        enabled.add(site)
                        if keep:
                            secret(
                                "sso",
                                json.dumps(
                                    {"cookies": cookies, "sites": sorted(enabled)}
                                ),
                            )
                            if cookies:
                                write(FLAG, "enabled\n")
                            else:
                                FLAG.unlink(missing_ok=True)
                                if not silent:
                                    print(
                                        "未取得可复用的统一认证会话，已关闭自动恢复。"
                                    )
                        if not silent:
                            print(site + " 登录验证成功。", flush=True)
                    finally:
                        ctx.close()
            finally:
                browser.close()
            return success


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if len(sys.argv) != 3 or sys.argv[1] != "renew" or sys.argv[2] not in HOSTS:
            sys.exit(2)
        sys.exit(0 if attempt([sys.argv[2]], silent=True) else 1)
    except Exception:
        sys.exit(1)
