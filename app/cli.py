"""Single local entry point. Stdio only, no remote management tools."""

import os, sys, asyncio, json, subprocess, argparse, shutil, getpass, webbrowser
from resources_local import install_ocr, install_tunnel, tunnel_binary, ocr_ok
from common import VERSION, STATE, ROOT, TOOLS, ROUTES, BIN, secret, env


def worker(site):
    if site == "canvas":
        from sjtu_canvas.server import build_server

        server = build_server()
    elif site == "shuiyuan":
        from shuiyuan_readonly.server import build_server

        server = build_server()
    else:
        sys.path.insert(0, str(ROOT / site))
        from server import mcp as server
    server.run(transport="stdio")


def prompt(label):
    if not sys.stdin.isatty():
        raise RuntimeError("interactive terminal")
    return getpass.getpass(label).strip()


def authorize(site, remember, supplied=None):
    if site in ("jw", "canvas", "both"):
        from login import attempt

        return attempt(
            ["canvas", "jw"] if site == "both" else [site], remember=remember
        )
    if remember:
        raise ValueError("SSO only")
    if site == "jcourse":
        from jcourse import access

        print(
            "浏览器中创建个人选课社区 API 密钥，复制到本机终端，勿发给聊天。",
            access.KEY_PAGE,
        )
        if supplied is None:
            webbrowser.open(access.KEY_PAGE)
        key = supplied if supplied is not None else prompt("选课社区密钥（隐藏输入）> ")
        if not access.KEY_FORMAT.fullmatch(key):
            print("密钥格式不正确。")
            return False
        access.account(key=key)
        access.credential(access.COURSE_KEY, key)
    elif site == "shuiyuan":
        from shuiyuan_readonly import auth

        if supplied is not None:
            auth.finish(supplied)
            return True
        url = auth.start()
        print("在浏览器确认 Shuiyuan Read Only 只申请 read 权限。请勿分享授权链接。")
        if not webbrowser.open(url):
            print(url)
        auth.finish(prompt("粘贴页面返回的 encrypted payload（隐藏输入）> "))
    print("授权已保存在本机。")
    return True


async def doctor():
    from catalog import connect

    specs = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))

    async def check(site):
        try:
            async with connect(site) as (_, items):
                for alias, (group, name) in ROUTES.items():
                    if site != group:
                        continue
                    item = items[name]
                    if (
                        item.inputSchema != specs[alias]["inputSchema"]
                        or not item.annotations.readOnlyHint
                        or item.annotations.destructiveHint
                    ):
                        raise ValueError("interface mismatch")
                print(site, len(TOOLS[site]), "OK")
                return True
        except Exception:
            print(site, "FAILED")
            return False

    def browser():
        probe = (
            "from playwright.sync_api import sync_playwright\n"
            "from pathlib import Path\n"
            "with sync_playwright() as p:\n"
            "    raise SystemExit(0 if Path(p.chromium.executable_path).is_file() else 1)"
        )
        return (
            subprocess.run(
                [sys.executable, "-Xutf8", "-B", "-c", probe],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=18,
            ).returncode
            == 0
        )

    try:
        ready = await asyncio.to_thread(browser)
    except Exception:
        ready = False
    print(
        "Chromium",
        "OK" if ready else "未检测到或驱动异常，请运行 browser-install 后复查",
    )
    print("Tesseract OCR", "OK" if ocr_ok() else "未安装（可选）")
    return all(await asyncio.gather(*(check(s) for s in TOOLS)))


async def verify(site):
    from gateway import dispatch, workers, unpack

    probes = {
        "canvas": ("status", "authenticated"),
        "jw": ("jw_catalog", "authorized"),
        "jcourse": ("jcourse_status", "status"),
        "shuiyuan": ("whoami", "ok"),
    }

    async def check(k):
        name, field = probes[k]
        r = await dispatch(k, name, {})
        d = unpack(r)
        details = d["error"] if isinstance(d.get("error"), dict) else d
        ok = not r.isError and d.get(field) in (True, "authorized")
        print(
            k,
            "授权有效"
            if ok
            else details.get("reauth_command")
            or "尚未确认授权，请检查网络或凭据存储。",
        )
        return ok

    try:
        return all(
            await asyncio.gather(
                *(check(k) for k in (probes if site == "all" else [site]))
            )
        )
    finally:
        await asyncio.gather(*(w.close() for w in workers.values()))


def command():
    return [sys.executable, "-Xutf8", "-B", str(ROOT / "cli.py"), "serve"]


def config():
    return {"command": sys.executable, "args": command()[1:]}


def codex(action):
    executable = shutil.which("codex")
    if not executable:
        sys.exit(
            "未找到 Codex CLI。请用 config 命令查看通用 MCP 配置，或先安装 Codex CLI。"
        )
    name = "sjtu_community"
    result = subprocess.run(
        [executable, "mcp", "list", "--json"], capture_output=True, check=True
    )
    current = next(
        (item for item in json.loads(result.stdout) if item["name"] == name), None
    )
    if action == "remove":
        transport = (current or {}).get("transport", {})
        if str(ROOT / "cli.py") not in transport.get("args", []):
            sys.exit("没有找到指向当前目录的注册，未移除其他配置。")
        return subprocess.run([executable, "mcp", "remove", name]).returncode == 0
    if current:
        sys.exit("已注册 sjtu_community。如需更换位置，请先执行 codex-remove。")
    return (
        subprocess.run([executable, "mcp", "add", name, "--", *command()]).returncode
        == 0
    )


def tunnel(setup, supplied=None, background=False):
    import re
    from pathlib import Path

    executable = tunnel_binary()
    if not executable:
        sys.exit("请先将 OpenAI 官方 tunnel-client 加入 PATH。")
    profile = STATE / "gateway.yaml"
    if setup:
        if profile.exists():
            sys.exit("已有隧道配置，请勿重复创建。")
        tid = (
            supplied[0] if supplied is not None else input("个人 Tunnel ID > ").strip()
        )
        if not re.fullmatch(r"tunnel_(?:[a-z0-9]{4}_)?[a-z0-9]{32}", tid):
            sys.exit("隧道 ID 格式错误。")
        key = (
            supplied[1]
            if supplied is not None
            else prompt("本人隧道运行密钥（隐藏输入）> ")
        )
        if not key.startswith("sk-") or any(c.isspace() for c in key):
            sys.exit("运行密钥格式错误。")
        cmd = " ".join(
            '"' + Path(p).as_posix() + '"' if i in (0, 3) else p
            for i, p in enumerate(command())
        )
        subprocess.run(
            [
                executable,
                "init",
                "--profile-dir",
                str(STATE),
                "--profile",
                "gateway",
                "--tunnel-id",
                tid,
                "--health-listen-addr",
                "127.0.0.1:0",
                "--mcp-command",
                cmd,
            ],
            check=True,
        )
        try:
            secret("tunnel-runtime", key)
        except Exception:
            profile.unlink(missing_ok=True)
            raise
        print("配置已保存。运行 tunnel-start 并保持终端打开。")
        return True
    if not profile.is_file():
        sys.exit("请先执行 tunnel-setup。")
    key = secret("tunnel-runtime")
    if not key:
        sys.exit("运行密钥不可用。")
    args = [executable, "run", "--profile-file", str(profile), "--log.level", "warn"]
    environment = {**env(), "CONTROL_PLANE_API_KEY": key}
    if background:
        return subprocess.Popen(
            args,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return subprocess.run(args, env=environment).returncode == 0


def menu():
    entries = [
        ("检查四个模块", ["doctor"]),
        ("连接本机 Codex", ["codex-add"]),
        ("联合登录 Canvas 和教务网（沿用当前复用设置）", ["login"]),
        ("联合登录并在本机记住 jAccount 会话", ["login", "--remember"]),
        ("授权水源只读", ["login", "shuiyuan"]),
        ("授权选课社区", ["login", "jcourse"]),
        ("在线检查本人授权", ["verify"]),
        ("显示其他 MCP 客户端配置", ["config"]),
        ("配置个人 ChatGPT 隧道（可选）", ["tunnel-setup"]),
        ("运行 ChatGPT 隧道（可选，保持窗口打开）", ["tunnel-start"]),
        ("关闭统一会话复用并清除 jAccount 缓存", ["forget"]),
        ("清除本机四站授权和统一会话", ["logout"]),
    ]
    while True:
        print(f"\n交大助手 {VERSION}  |  个人只读版")
        for i, (title, _) in enumerate(entries, 1):
            print(f"  {i:2}. {title}")
        n = input("输入序号，0 退出 > ").strip()
        if n == "0":
            return True
        if n.isdigit() and 1 <= int(n) <= len(entries):
            subprocess.run([*command()[:-1], *entries[int(n) - 1][1]], check=False)


def logout():
    from common import lock

    with lock("login"):
        (STATE / "remember").unlink(missing_ok=True)
        for name in ("sso", "jw", "jcourse", "shuiyuan"):
            secret(name, clear=True)
        for name in ("canvas/session.json", "shuiyuan/pending.json"):
            (STATE / name).unlink(missing_ok=True)
    print("已清除本机四站授权，不影响隧道密钥。若需撤销站点授权，请前往相应网站。")
    return True


def main():
    os.environ.pop("CONTROL_PLANE_API_KEY", None)
    os.umask(0o077)
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if len(sys.argv) == 1:
        sys.argv.append(
            "gui"
            if (
                os.name == "nt"
                or os.environ.get("DISPLAY")
                or os.environ.get("WAYLAND_DISPLAY")
            )
            else "menu"
        )
    p = argparse.ArgumentParser(prog=BIN, description="交大助手 · 个人只读 MCP")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in (
        "gui",
        "menu",
        "serve",
        "doctor",
        "logout",
        "config",
        "codex-add",
        "codex-remove",
        "forget",
        "tunnel-setup",
        "tunnel-start",
        "tunnel-remove",
        "browser-install",
        "ocr-install",
        "tunnel-install",
    ):
        sub.add_parser(cmd)
    a = sub.add_parser("login")
    a.add_argument("site", choices=["both", *TOOLS], nargs="?", default="both")
    a.add_argument("--remember", action="store_true")
    sub.add_parser("verify").add_argument(
        "site", choices=["all", *TOOLS], nargs="?", default="all"
    )
    sub.add_parser("worker").add_argument("site", choices=list(TOOLS))
    args = p.parse_args()
    match args.cmd:
        case "gui":
            try:
                if (
                    sys.platform == "linux"
                    and os.environ.get("DISPLAY")
                    and not (
                        os.environ.get("WAYLAND_DISPLAY")
                        or os.environ.get("QT_QPA_PLATFORM")
                    )
                ):
                    import ctypes

                    ctypes.CDLL("libxcb-cursor.so.0")
                from desktop import start
            except (ImportError, OSError):
                print(
                    "缺少桌面库。Linux 请检查 libegl1、libgl1 和 libxcb-cursor0。暂时进入文字菜单。"
                )
                return menu()

            return start()
        case "menu":
            return menu()
        case "worker":
            worker(args.site)
        case "serve":
            import gateway

            asyncio.run(gateway.main())
        case "logout":
            return logout()
        case "doctor":
            return asyncio.run(doctor())
        case "verify":
            return asyncio.run(verify(args.site))
        case "config":
            print(
                json.dumps(
                    {"mcpServers": {"sjtu_community": config()}},
                    indent=2,
                    ensure_ascii=False,
                )
            )
        case "codex-add" | "codex-remove":
            return codex(args.cmd.split("-")[1])
        case "login":
            return authorize(args.site, args.remember)
        case "forget":
            from login import forget

            forget()
        case "ocr-install":
            install_ocr()
        case "tunnel-install":
            install_tunnel()
        case "browser-install":
            return (
                subprocess.run(
                    [sys.executable, "-m", "playwright", "install", "chromium"]
                ).returncode
                == 0
            )
        case "tunnel-remove":
            secret("tunnel-runtime", clear=True)
            (STATE / "gateway.yaml").unlink(missing_ok=True)
            print("已移除本机隧道配置和密钥。请在个人平台撤销对应密钥。")
        case "tunnel-start" | "tunnel-setup":
            return tunnel(args.cmd == "tunnel-setup")
    return True


if __name__ == "__main__":
    try:
        sys.exit(0 if main() else 1)
    except KeyboardInterrupt:
        sys.exit(130)
    except BlockingIOError:
        sys.exit("已有登录流程在运行。")
    except Exception as exc:
        sys.exit(
            "本机操作失败，请检查网络、浏览器、依赖和系统凭据存储。错误类型 "
            + type(exc).__name__
        )
