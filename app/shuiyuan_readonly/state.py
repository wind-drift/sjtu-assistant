import json
from common import STATE, secret, write_bytes, protect, unprotect
from .errors import ReaderError


def state_dir():
    path = STATE / "shuiyuan"
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return path


def write_private(name, data):
    write_bytes(state_dir() / name, protect(json.dumps(data).encode()))


def read_private(name):
    p = state_dir() / name
    if not p.exists():
        return {}
    if p.is_symlink() or p.stat().st_size > 65536:
        raise ReaderError("state_invalid", "文件无效")
    return json.loads(unprotect(p.read_bytes()))


class CredentialStore:
    def load(self):
        try:
            return json.loads(secret("shuiyuan") or "{}")
        except Exception:
            raise ReaderError("keyring", "无法访问系统凭据存储。") from None

    def save(self, value):
        secret("shuiyuan", json.dumps(value))
        return "system"

    def clear(self):
        secret("shuiyuan", clear=True)
