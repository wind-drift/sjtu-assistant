"""Optional external assets, downloaded explicitly with fixed SHA-256 digests."""

import hashlib
import io, shutil


import zipfile
from urllib.request import urlopen
from common import WIN, ROOT, write_bytes

DATA = ROOT.parent / ".runtime" / "tessdata"
TUNNEL = DATA.parent / "bin" / ("tunnel-client.exe" if WIN else "tunnel-client")
LANGS = {
    "chi_sim": "a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730",
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(url, expected):
    with urlopen(url, timeout=90) as source:
        blob = source.read(64 * 1024 * 1024 + 1)
    if digest(blob) != expected:
        raise ValueError("Unexpected download checksum")
    return blob


def install_ocr():
    for lang, sha in LANGS.items():
        file = DATA / (lang + ".traineddata")
        if not file.exists() or digest(file.read_bytes()) != sha:
            write_bytes(
                file,
                checked(
                    "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/"
                    + file.name,
                    sha,
                ),
            )
    print("中英文 OCR 语言包已校验。")


def ocr_ok():
    try:
        import tesserocr
        tesserocr.tesseract_version()

        return all(
            digest((DATA / (lang + ".traineddata")).read_bytes()) == sha
            for lang, sha in LANGS.items()
        )
    except (OSError, ImportError):
        return False


def tunnel_binary():
    return str(TUNNEL) if TUNNEL.is_file() else shutil.which("tunnel-client")


def install_tunnel():
    if tunnel_binary():
        return
    platform, sha = (
        ("windows", "9a6916c05318ec1eca4caeb2b1706e6f888560476633784aa93b887519bc5e36")
        if WIN
        else (
            "linux",
            "efec9415c4a565f569d93cb535782428bf53d0ec9566afbb80a352e8525c192f",
        )
    )
    url = f"https://github.com/openai/tunnel-client/releases/download/v0.0.23/tunnel-client-v0.0.23-{platform}-amd64.zip"
    with zipfile.ZipFile(io.BytesIO(checked(url, sha))) as z:
        write_bytes(TUNNEL, z.read(TUNNEL.name))
    TUNNEL.chmod(0o700)
    print("已校验并安装 OpenAI tunnel-client。")


if __name__ == "__main__":
    install_ocr()
