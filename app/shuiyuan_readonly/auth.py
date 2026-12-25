import base64
import hmac
import json
import secrets
import time
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .errors import ReaderError
from .state import CredentialStore, read_private, state_dir, write_private

SITE = "https://shuiyuan.sjtu.edu.cn"


def start(*, legacy_padding: bool = False) -> str:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nonce, client_id = secrets.token_urlsafe(24), str(uuid.uuid4())
    mode = "pkcs1" if legacy_padding else "oaep"
    write_private(
        "pending.json",
        {
            "private_key": private.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
            "nonce": nonce,
            "client_id": client_id,
            "expires": time.time() + 1800,
            "padding": mode,
        },
    )
    public = (
        private.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode()
    )
    return (
        SITE
        + "/user-api-key/new?"
        + urlencode(
            {
                "application_name": "Shuiyuan Read Only",
                "client_id": client_id,
                "scopes": "read",
                "public_key": public,
                "nonce": nonce,
                "padding": mode,
            }
        )
    )


def finish(payload: str) -> str:
    pending = read_private("pending.json")
    if not pending or pending.get("expires", 0) < time.time():
        (state_dir() / "pending.json").unlink(missing_ok=True)
        raise ReaderError(
            "auth_expired", "授权申请不存在或已过期，请重新运行 auth start。"
        )
    if len(payload) > 10000:
        raise ReaderError("auth_invalid", "授权返回内容过长。")
    try:
        payload = payload.strip()
        if payload.startswith("https://"):
            params = parse_qs(urlsplit(payload).query)
            payload = params.get("payload", [""])[0]
        elif payload.startswith("payload="):
            payload = parse_qs(payload).get("payload", [""])[0]
        ciphertext = base64.b64decode("".join(payload.split()), validate=True)
        private = serialization.load_pem_private_key(
            pending["private_key"].encode(), None
        )
        pad = (
            padding.PKCS1v15()
            if pending["padding"] == "pkcs1"
            else padding.OAEP(
                mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None
            )
        )
        result = json.loads(private.decrypt(ciphertext, pad))
        if not hmac.compare_digest(str(result.get("nonce", "")), pending["nonce"]):
            raise ValueError("nonce")
        key = result["key"]
        if not isinstance(key, str) or not 16 <= len(key) <= 512 or not key.isalnum():
            raise ValueError("key")
    except Exception:
        raise ReaderError(
            "auth_invalid",
            "授权内容无法验证；未保存凭证。请检查申请和返回内容是否匹配。",
        ) from None
    store = CredentialStore()
    existing = store.load()
    existing.update(api_key=key, client_id=pending["client_id"], mode="api")
    backend = store.save(existing)
    (state_dir() / "pending.json").unlink(missing_ok=True)
    return backend


def import_cookie(value: str) -> str:
    value = value.strip()
    if not 8 <= len(value) <= 8192 or any(
        ord(c) < 33 or ord(c) > 126 or c in ';,"\\' for c in value
    ):
        raise ReaderError(
            "cookie_invalid",
            "只粘贴 _t 的值，不要包含 Cookie 名称、空格或其他 Cookie。",
        )
    store = CredentialStore()
    data = store.load()
    data["cookie_t"] = value
    data["mode"] = "api"
    return store.save(data)


def set_mode(mode: str) -> None:
    if mode not in {"api", "cookie-assets", "cookie-all"}:
        raise ReaderError("auth_mode", "认证模式不支持。")
    store = CredentialStore()
    data = store.load()
    if mode != "api" and not data.get("cookie_t"):
        raise ReaderError("auth_required", "请先在本机导入 Cookie。")
    if mode != "cookie-all" and not data.get("api_key"):
        raise ReaderError(
            "auth_required", "此模式需要只读 API Key；请先完成 API 授权。"
        )
    data["mode"] = mode
    store.save(data)


def status() -> dict:
    store = CredentialStore()
    data = store.load()
    pending = read_private("pending.json")
    return {
        "api_key_present": bool(data.get("api_key")),
        "cookie_present": bool(data.get("cookie_t")),
        "mode": data.get("mode", "api"),
        "pending_authorization": bool(
            pending and pending.get("expires", 0) > time.time()
        ),
        "keyring_available": store.backend is not None,
    }
