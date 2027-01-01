"""Same Windows account only. No network service and no application credentials."""
import ctypes as ct
from ctypes import wintypes as w
import hashlib
import os
import json
import secrets
import stat

from astrbot.api.star import StarTools
from astrbot.core.utils.runtime_env import is_packaged_desktop_runtime
import time
from pathlib import Path

ENTROPY=b"GovernorDesk/PairedLocal/1"
ROOT = None

def need(ok):
    if not ok:
        raise PermissionError("field check failed")

def safe(p):
    # Check in parent-first order, before following any directory links.
    need(p.is_absolute() and ".." not in p.parts and len(p.drive) == 2 and p.drive[1] == ":")
    for item in (*reversed(p.parents), p):
        try:
            attrs = item.lstat().st_file_attributes
        except FileNotFoundError:
            break
        need(not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    need(p.resolve() == p)
    return p


def plugin_directory(name):
    # 4.30.5 creates the directory and resolves links in get_data_dir.
    # Check the original path first, then require the official result to match.
    base = os.environ.get("ASTRBOT_ROOT")
    if not base:
        base = Path.home() / ".astrbot" if is_packaged_desktop_runtime() else Path.cwd()
    base = Path(base)
    need(base.is_absolute() and len(base.drive) == 2 and base.drive[1] == ":")
    need(ct.WinDLL("kernel32.dll").GetDriveTypeW(ct.c_wchar_p(base.anchor)) == 3)
    expected = safe(base / "data" / "plugin_data" / name)
    actual = StarTools.get_data_dir(name)
    need(actual == expected and safe(expected).is_dir())
    return actual

def digest(data):
    return hashlib.sha256(data).hexdigest()

class Blob(ct.Structure):
    _fields_=[("size",w.DWORD),("p",ct.c_void_p)]

def dp(raw, encrypt, tag=ENTROPY):
    buf=ct.create_string_buffer(raw)
    src=Blob(len(raw),ct.addressof(buf))
    ent=ct.create_string_buffer(tag)
    salt=Blob(len(tag),ct.addressof(ent))
    result=Blob()
    dll=ct.WinDLL("crypt32.dll")
    fn=dll.CryptProtectData if encrypt else dll.CryptUnprotectData
    try:
        need(fn(ct.byref(src),None,ct.byref(salt),None,None,1,ct.byref(result)))
        return ct.string_at(result.p,result.size)
    finally:
        ct.memset(src.p,0,src.size)
        if result.p:
            ct.memset(result.p,0,result.size)
            ct.WinDLL("kernel32.dll").LocalFree(ct.c_void_p(result.p))



def path(name):
    need(ROOT is not None)
    return safe(ROOT/(name+".bin"))


def limit(name):
    return 2 * 1024 * 1024 if name in ("state", "request", "work") else 65536


def load(name):
    with path(name).open("rb") as f:
        raw=f.read(limit(name)+1)
    need(0<len(raw)<=limit(name))
    obj=json.loads(dp(raw,False).decode("utf8"))
    need(isinstance(obj,dict))
    return obj


def save(name,obj):
    data=dp(json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf8"),True)
    need(len(data)<=limit(name))
    tmp=path("new-"+secrets.token_hex(8))
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        publish(tmp, name)
    finally:
        tmp.unlink(missing_ok=True)


def publish(tmp, name):
    # Windows MoveFileEx may reject an open destination despite FILE_SHARE_DELETE.
    # Only republish a completed UI snapshot. Never retry a request, grant or send.
    if name in ("state", "solo-state"):
        for pause in (0.002, 0.008):
            try:
                tmp.replace(path(name))
                return
            except PermissionError as ex:
                if getattr(ex, "winerror", None) not in (5, 32):
                    raise
                time.sleep(pause)
    tmp.replace(path(name))


def lock_host(name):
    import msvcrt
    global ROOT
    ROOT = plugin_directory(name)
    file=path("host-lock").open("a+b")
    try:
        file.seek(0)
        msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        return file
    except Exception:
        file.close()
        raise


class Snapshot:
    """A failed publication can only retry state, never claim or execute a turn."""
    def __init__(self, name, work):
        self.name, self.work = name, work
        self.dirty = self.cleanup = False
        self.failures = 0

    def publish(self, owner, *, release=False):
        self.cleanup |= release
        self.dirty = True
        try:
            owner.write()
            if self.cleanup:
                path(self.work).unlink(missing_ok=True)
                self.cleanup = False
        except Exception:
            self.failures += 1
            if self.failures == 1:
                import logging
                logging.getLogger(__name__).warning("IPC_WRITE %s", self.name)
            return False
        self.dirty = False
        self.failures = 0
        return True
