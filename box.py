"""Same Windows account only. No network service and no application credentials."""
import ctypes as ct
from ctypes import wintypes as w
import hashlib
import os
import json
import secrets
import time
from pathlib import Path

ENTROPY=b"GovernorDesk/PairedLocal/1"
ROOT=Path(os.environ["LOCALAPPDATA"])/"GovernorDesk"/"PairedLocal"

def need(ok):
    if not ok:
        raise PermissionError("field check failed")

def safe(p):
    need(p.is_absolute() and p.resolve()==p and not p.is_symlink()
         and not any(q.is_junction() or q.is_symlink() for q in p.parents))
    return p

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


def lock_host():
    import msvcrt
    safe(ROOT).mkdir(parents=True,exist_ok=True)
    file=path("host-lock").open("a+b")
    try:
        file.seek(0)
        msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
        return file
    except Exception:
        file.close()
        raise
