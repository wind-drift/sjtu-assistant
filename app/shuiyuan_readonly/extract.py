import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from .errors import ReaderError


async def extract(data, *, kind, filename, mime, offset=0, limit=20000):
    if not 0 <= offset <= 1_000_000 or not 1 <= limit <= 20000:
        raise ReaderError("invalid_range", "读取范围超出限制。")
    suffix = Path(filename).suffix.lower()
    # Files exist only for the decoder process and are removed on every exit path.
    with tempfile.TemporaryDirectory(prefix="shuiyuan-decode-") as directory:
        path = Path(directory) / "input"
        path.write_bytes(data)
        path.chmod(0o600)
        env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "SYSTEMROOT", "LANG", "LC_ALL"}
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-X",
            "utf8",
            str(Path(__file__).with_name("extract_worker.py")),
            kind,
            str(path),
            suffix,
            mime,
            str(offset),
            str(limit),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=env,
            cwd=directory,
        )
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout=20)
        except (TimeoutError, asyncio.CancelledError):
            process.kill()
            await process.wait()
            if asyncio.current_task().cancelling():
                raise
            raise ReaderError(
                "parse_timeout", "文件解析超时，已终止解析进程。"
            ) from None
        if process.returncode != 0 or len(out) > 6 * 1024**2:
            raise ReaderError("parse_failed", "文件解析进程被安全限制终止。")
        try:
            result = json.loads(out)
        except ValueError:
            raise ReaderError("parse_failed", "文件解析没有返回有效结果。") from None
        if not result.get("ok"):
            raise ReaderError(
                result.get("error", "parse_failed"), result.get("message", "解析失败。")
            )
        return result
