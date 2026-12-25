import json
from common import exclusive as file_lock, write_bytes, protect, unprotect

HOST = "oc.sjtu.edu.cn"


def exclusive(path):
    return file_lock(path.parent / ".session.lock")


def replace(path, data):
    write_bytes(path, protect(json.dumps(data, ensure_ascii=False).encode()))


def load(path):
    return json.loads(unprotect(path.read_bytes()))


def login_save(path, data):
    with exclusive(path):
        replace(path, data)


def rotate(path, stamp, jar):
    # Ignore a response that raced with a newer login, logout or another process.
    with exclusive(path):
        if not path.exists() or path.stat().st_mtime_ns != stamp:
            return -1
        data = load(path)
        old = {
            (c["name"], c.get("path", "/")): c
            for c in data["cookies"]
            if c["domain"].lstrip(".") == HOST
        }
        current = {}
        for cookie in jar:
            if cookie.domain.lstrip(".") != HOST or cookie.is_expired():
                continue
            key = (cookie.name, cookie.path)
            item = dict(old.get(key, {}))
            item.update(
                name=cookie.name,
                value=cookie.value,
                domain=cookie.domain,
                path=cookie.path,
                secure=True,
                expires=cookie.expires if cookie.expires is not None else -1,
            )
            if cookie.has_nonstandard_attr("HttpOnly"):
                item["httpOnly"] = True
            same = cookie.get_nonstandard_attr("SameSite")
            if same and same.capitalize() in ("Strict", "Lax", "None"):
                item["sameSite"] = same.capitalize()
            current[key] = item
        if old != current:
            data["cookies"] = list(current.values())
            data["origins"] = [
                o
                for o in data.get("origins", [])
                if o.get("origin") == "https://" + HOST
            ]
            replace(path, data)
        return path.stat().st_mtime_ns
