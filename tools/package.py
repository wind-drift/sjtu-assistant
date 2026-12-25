"""Build deterministic, per-platform archives from reviewed release files."""

import hashlib
from pathlib import Path
import zipfile
import sys
import re

ROOT = Path(__file__).resolve().parents[1]
version = re.search(
    r'VERSION = "([0-9.]+)"', (ROOT / "app/common.py").read_text(encoding="utf8")
).group(1)
base = f"SJTU-Assistant-{version}"
out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist"
out.mkdir(exist_ok=True, parents=True)
shared = """README.md GUIDE.md setup.py requirements.in skill/SKILL.md tests/check.py tests/desktop.py
app/catalog.json app/jw/links.json app/jw/reads.txt app/tick.svg""".split()
for directory, names in [
    ("app", "catalog cli common desktop gateway login resources_local"),
    ("app/jcourse", "access server"),
    ("app/jw", "auth portal server"),
    (
        "app/shuiyuan_readonly",
        "__init__ auth content errors extract extract_worker network policy reader server state",
    ),
    (
        "app/sjtu_canvas",
        "__init__ captions core extract ocr_worker recordings server session_io",
    ),
]:
    shared.extend(f"{directory}/{n}.py" for n in names.split())
checks = []
for platform, extras in [
    ("Linux", ["sjtu", "install.sh"]),
    ("Windows", ["install.cmd", "sjtu.cmd"]),
]:
    stem = base + "-" + platform + "-x64"
    target = out / (stem + ".zip")
    start = (
        "全部解压后固定目录，首次安装需要联网。无需预装 Python。\n"
        + (
            "双击 install.cmd 安装，成功后双击 sjtu.cmd。\n"
            if platform == "Windows"
            else "在解压目录执行 sh install.sh 安装，再运行 ./sjtu。\n"
        )
        + "按需授权站点，在本机连接页添加 Codex，或在 ChatGPT 页配置个人隧道。\n仅限个人使用。不要共享登录信息、隧道或密钥。详见 GUIDE.md。\n"
    )
    with zipfile.ZipFile(target, "w") as z:
        for rel in sorted(
            shared
            + extras
            + ["requirements-" + platform.lower() + ".txt", "先读我.txt"]
        ):
            if rel == "先读我.txt":
                data = start.replace("\n", "\r\n").encode("utf-8-sig")
            else:
                file = ROOT / rel
                if file.is_symlink() or not file.resolve().is_relative_to(ROOT):
                    raise ValueError(rel)
                data = file.read_bytes()
                data = data.replace(b"\r\n", b"\n")
                if rel.endswith(".cmd"):
                    data = data.replace(b"\n", b"\r\n")
            if re.search(
                rb"/home/|\\Users\\|/Users/|-----BEGIN [A-Z ]*PRIVATE KEY|sk-[A-Za-z0-9_-]{16,}|tunnel_[a-z0-9_]{20,}|jc_[0-9a-f]{16}_|plugin_asdk_app_|github_pat_|ghp_[A-Za-z0-9]{15,}",
                data,
            ):
                raise ValueError("Inspect private reference in " + rel)
            info = zipfile.ZipInfo(stem + "/" + rel)
            info.create_system = 3
            info.external_attr = (
                0o100755 if rel in ("sjtu", "install.sh") else 0o100644
            ) << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(target) as z:
        if z.testzip():
            raise RuntimeError("Corrupt archive")
    checks.append(hashlib.sha256(target.read_bytes()).hexdigest() + "  " + target.name)
(out / (base + "-SHA256SUMS.txt")).write_bytes(("\n".join(checks) + "\n").encode())
print(*checks, sep="\n")
