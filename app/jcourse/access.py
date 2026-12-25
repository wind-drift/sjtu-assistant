import os, json, re, logging, httpx
from common import secret, BIN

SITE = "https://course.sjtu.plus"
KEY_PAGE = SITE + "/api-key"
COURSE_KEY = "jcourse"
REAUTH_COMMAND = BIN + " login jcourse"
KEY_FORMAT = re.compile(r"jc_[a-fA-F0-9]{16}_[a-fA-F0-9]{32}")

logging.getLogger("httpx").setLevel(logging.WARNING)

# GNOME may spell its SOCKS proxy as socks://. HTTPX requires an explicit version.
for proxy_name in (
    "all_proxy",
    "ALL_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "http_proxy",
    "HTTP_PROXY",
):
    proxy = os.environ.get(proxy_name, "")
    if proxy.startswith("socks://"):
        os.environ[proxy_name] = "socks5h://" + proxy.removeprefix("socks://")


class AccessError(Exception):
    def __init__(self, code, message, *, status=None):
        super().__init__(message)
        self.code = code
        self.status = status


def credential(kind, new_value=None):
    try:
        return secret(kind, new_value)
    except Exception:
        raise AccessError("keyring", "无法访问系统凭据存储。") from None


def popup_login():
    return False


def request(path, params=None, *, key=None):
    key = key if key is not None else credential(COURSE_KEY)
    if not key or not KEY_FORMAT.fullmatch(key):
        raise AccessError("auth_required", "选课社区需要在本机上手动授权。")
    query = {name: value for name, value in (params or {}).items() if value is not None}
    try:
        # A fresh client prevents a stale session cookie from masking a revoked key.
        with httpx.Client(timeout=12, follow_redirects=False) as client:
            response = client.get(
                SITE + "/api" + path,
                params=query,
                headers={
                    "Authorization": "Bearer " + key,
                    "Accept": "application/json",
                },
            )
    except httpx.RequestError:
        raise AccessError("network_error", "暂时无法连接选课社区。") from None
    except (ValueError, ImportError):
        raise AccessError(
            "proxy_config_error", "无法使用当前终端的网络代理设置。"
        ) from None
    status = response.status_code
    if status == 401:
        raise AccessError(
            "auth_required", "选课社区授权已失效，请在本机上重新授权。", status=status
        )
    if status == 429:
        raise AccessError("rate_limited", "选课社区限流，请稍后重试。", status=status)
    if not response.is_success:
        raise AccessError(
            "upstream_error", f"选课社区返回 HTTP {status}。", status=status
        )
    try:
        # Redact the exact credential even if an upstream endpoint reflects it.
        return json.loads(response.text.replace(key, "[REDACTED]"))
    except (ValueError, UnicodeError):
        raise AccessError(
            "invalid_response", "选课社区返回了无法读取的响应。"
        ) from None


def account(*, key=None):
    data = request("/auth/me", key=key)
    if not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] <= 0:
        raise AccessError("invalid_response", "选课社区未返回有效的用户资料。")
    return data
