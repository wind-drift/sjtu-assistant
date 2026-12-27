"""Build the Windows DSH bootstrap ZIP without installed runtimes or profiles."""

import hashlib
import sys
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "integrations" / "dsh-windows"
FILES = (
    "Check.cmd",
    "Install.cmd",
    "README.md",
    "Start-DSH.cmd",
    "package-lock.json",
    "package.json",
    "probe.mjs",
    "setup.ps1",
)


def build(out):
    out.mkdir(exist_ok=True, parents=True)
    target = out / "SJTU-DSH-Windows-x64.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for name in FILES:
            source = SOURCE / name
            if source.is_symlink() or source.resolve().parent != SOURCE.resolve():
                raise ValueError(name)
            data = source.read_bytes().replace(b"\r\n", b"\n")
            if name.endswith(".cmd"):
                data = data.replace(b"\n", b"\r\n")
            if name.endswith(".ps1") and not data.startswith(b"\xef\xbb\xbf"):
                raise ValueError("Windows PowerShell requires a UTF-8 BOM")
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() or archive.namelist() != list(FILES):
            raise RuntimeError("Invalid DSH archive")
    print(hashlib.sha256(target.read_bytes()).hexdigest(), target.name)


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE.parents[1] / "dist")
