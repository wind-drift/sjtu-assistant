"""Install into this unpacked directory. Never asks for account credentials."""

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

base = Path(__file__).resolve().parent
windows = os.name == "nt"
platform = "windows" if windows else "linux"
venv_path = base / ".venv"
exe = venv_path / ("Scripts/python.exe" if windows else "bin/python")
args = set(sys.argv[1:])
if args - {"--skip-browser", "--uv", "--skip-ocr"}:
    sys.exit("Allowed arguments: --skip-browser, --skip-ocr, --uv")
if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
    sys.exit("Please use 64-bit Python 3.12.")
if sys.platform not in ("linux", "win32"):
    sys.exit("This release supports Linux and Windows.")
os.chdir(base)
os.umask(0o077)


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


try:
    if "--uv" in args:
        if not exe.exists():
            run("uv", "venv", "--python", sys.executable, venv_path)
        pip = ["uv", "pip", "install", "--python", exe]
    else:
        venv.EnvBuilder(with_pip=True, symlinks=not windows).create(venv_path)
        pip = [exe, "-m", "pip", "install"]
    run(
        *pip,
        "--only-binary",
        ":all:",
        "--require-hashes",
        "-r",
        base / f"requirements-{platform}.txt",
    )
    if "--skip-browser" not in args:
        run(exe, "-m", "playwright", "install", "chromium")
    if "--skip-ocr" not in args:
        try:
            run(exe, "-Xutf8", "-B", base / "app/resources_local.py")
        except subprocess.CalledProcessError:
            print("语言包下载失败，仍可正常查询。请在桌面版的设置中重试。")
    run(exe, "-X", "utf8", "-B", base / "app/cli.py", "doctor")
    print("安装完成。请运行 sjtu.cmd 或 ./sjtu 打开交大助手。")
except (OSError, subprocess.CalledProcessError) as exc:
    sys.exit(
        "安装未完成。检查 Python 3.12、venv、网络或磁盘，修复后重新运行安装程序。"
        + type(exc).__name__
    )
