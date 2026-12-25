"""Portable runtime paths and restricted subprocess environment."""

import sys, os, tempfile
from contextlib import contextmanager
from pathlib import Path
import portalocker

WIN = os.name == "nt"
ROOT = Path(__file__).resolve().parent
BASE = (
    Path(os.environ["LOCALAPPDATA"])
    if WIN
    else Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
)
STATE = BASE / "sjtu-assistant-community"
JW = ROOT / "jw/auth.py"
BIN = r".\sjtu.cmd" if WIN else "./sjtu"
TOOLS = {
    "canvas": "status browse search fetch read_file read_image".split(),
    "jw": "jw_catalog jw_options jw_query".split(),
    "jcourse": (
        "jcourse_course_filters jcourse_get_course jcourse_get_review "
        "jcourse_list_reviews jcourse_review_trend jcourse_search_courses "
        "jcourse_search_teachers jcourse_status jcourse_teacher_courses"
    ).split(),
    "shuiyuan": "whoami search list_topics fetch read_file read_image".split(),
}
ROUTES = {
    (name if name.startswith(k + "_") else k + "_" + name): (k, name)
    for k, names in TOOLS.items()
    for name in names
}


def commands():
    return {
        k: [sys.executable, "-X", "utf8", "-B", str(ROOT / "cli.py"), "worker", k]
        for k in TOOLS
    }


@contextmanager
def exclusive(path, nonblocking=False):
    with path.open("a+b") as f:
        try:
            flags = portalocker.LOCK_EX | (portalocker.LOCK_NB if nonblocking else 0)
            portalocker.lock(f, flags)
        except portalocker.exceptions.LockException:
            raise BlockingIOError("busy") from None
        try:
            yield
        finally:
            portalocker.unlock(f)


def lock(name, nonblocking=False):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    return exclusive(STATE / (name + ".lock"), nonblocking)


def write_bytes(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def write(path, data):
    write_bytes(path, data.encode())


def protect(data):
    if not WIN:
        return data
    from win32crypt import CryptProtectData

    return CryptProtectData(data, "SJTU Assistant", None, None, None, 1)


def unprotect(data):
    if not WIN:
        return data
    from win32crypt import CryptUnprotectData

    return CryptUnprotectData(data, None, None, None, 1)[1]


def secret(kind, value=None, clear=False):
    if not kind.replace("-", "").isalnum():
        raise ValueError("credential name")
    if WIN:
        path = STATE / (kind + ".dpapi")
        if clear:
            path.unlink(missing_ok=True)
        elif value is not None:
            write_bytes(path, protect(value.encode()))
        elif path.exists():
            return unprotect(path.read_bytes()).decode()
        return None
    import secretstorage

    buspath = (
        Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "bus"
    )
    if buspath.is_socket():
        os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=" + str(buspath))
    attrs = {"application": "sjtu-assistant-community", "credential": kind}
    with secretstorage.dbus_init() as bus:
        ring = secretstorage.get_collection_by_alias(bus, "default")
        if ring.is_locked():
            raise RuntimeError("locked")
        if clear:
            for item in ring.search_items(attrs):
                item.delete()
        elif value is not None:
            ring.create_item(
                "SJTU Assistant · " + kind, attrs, value.encode(), replace=True
            )
        else:
            for item in ring.search_items(attrs):
                return item.get_secret().decode()
    return None


def env():
    allowed = set(
        (
            "HOME USER PATH LANG LC_ALL TERM DISPLAY WAYLAND_DISPLAY XAUTHORITY "
            "XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS XDG_SESSION_TYPE XDG_CURRENT_DESKTOP "
            "XDG_CONFIG_HOME XDG_STATE_HOME XDG_DATA_HOME PLAYWRIGHT_BROWSERS_PATH TESSDATA_PREFIX "
            "SYSTEMROOT WINDIR TEMP TMP PATHEXT COMSPEC APPDATA LOCALAPPDATA USERPROFILE "
            "USERNAME HOMEDRIVE HOMEPATH PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86) SYSTEMDRIVE"
        ).split()
    )
    return {
        **{k: v for k, v in os.environ.items() if k.upper() in allowed},
        "PYTHONUTF8": "1",
    }


VERSION = "0.3.0"
