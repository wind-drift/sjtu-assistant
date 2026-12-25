from pathlib import Path
from common import secret, BIN
from playwright.sync_api import Error as BrowserError, sync_playwright

HOST = "i.sjtu.edu.cn"
SITE = "https://" + HOST
HOME = SITE + "/xtgl/index_initMenu.html"
ROOT = Path(__file__).resolve().parent
LOGIN = BIN + " login jw"
SESSION = "jw"


class Problem(Exception):
    def __init__(self, code, msg):
        self.code = code
        super().__init__(msg)


def vault(kind, value=None):
    try:
        return secret(kind, value)
    except Exception:
        raise Problem("keyring", "无法访问系统凭据存储。") from None


def portal_only(cookies):
    return [
        dict(
            name=c["name"],
            value=c["value"],
            url=SITE + "/",
            secure=True,
            httpOnly=True,
            **({"expires": c["expires"]} if c.get("expires", -1) > 0 else {}),
        )
        for c in cookies
        if c["domain"].lstrip(".") == HOST
    ]
