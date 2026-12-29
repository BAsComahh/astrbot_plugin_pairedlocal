"""Single GD2 check over host-provided pipes. No endpoint, credentials or registration."""
import base64
import hashlib
import json
import re
import time



def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest().encode("ascii")


def _scope(g):
    # Preserve AppID type, field boundaries and the exact original Unicode strings.
    fields = [g.instance, g.app_id, g.platform, g.user_openid, g.umo, g.cid]
    return _sha(json.dumps(fields, ensure_ascii=False, separators=(",", ":")))


def sign(key, payload):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size != 2048:
        raise ValueError("invalid signing key")
    return key.sign(payload, padding.PKCS1v15(), hashes.SHA256())


async def _issue(g, prefix, digest, expected, sign, deadline):
    from . import scoped
    if (not scoped._live(g) or ":" in g.instance or ":" in g.user_openid
            or g.umo != f"{g.instance}:FriendMessage:{g.user_openid}"
            or _sha(g.umo) != digest or time.monotonic() >= deadline):
        return None
    manager = g.conversations
    cache, locks = manager.session_conversations, manager._selection_locks
    if type(cache) is not dict or not scoped._exact(
            locks, "astrbot.core.utils.session_lock", "SessionLockManager"):
        return None

    def selected():
        if (not scoped._live(g) or manager.session_conversations is not cache
                or manager._selection_locks is not locks or time.monotonic() >= deadline):
            return False
        cid = cache.get(g.umo)  # Never fall back to the conversation store.
        return type(cid) is str and cid == g.cid

    async with locks.acquire_lock(g.umo):
        if not selected():
            return None
        scope = _scope(g)
        now = time.time()
        expiry = int(now + min(30.0, g.expires - time.monotonic()))
        if scope != expected or expiry <= now or not selected():
            return None
        payload = prefix + b" MATCH " + digest + b" " + scope + b" " + str(expiry).encode("ascii")
        signature = sign(payload)
        if type(signature) is not bytes or len(signature) != 256 or not selected():
            return None
        return payload + b" " + base64.b64encode(signature) + b"\n", expiry


