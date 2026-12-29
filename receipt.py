from dataclasses import dataclass
import base64,re,hashlib,time,json
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding,rsa
def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest().encode("ascii")


def _scope(g):
    # Preserve AppID type, field boundaries and the exact original Unicode strings.
    fields = [g.instance, g.app_id, g.platform, g.user_openid, g.umo, g.cid]
    return _sha(json.dumps(fields, ensure_ascii=False, separators=(",", ":")))


@dataclass(frozen=True,repr=False)
class Address:
    cid: str
    instance: str
    app_id: str | int
    platform: str
    user_openid: str
    umo: str

def require(ok):
    if not ok:
        raise PermissionError("GD2 host binding")


def key_pin(public):
    require(isinstance(public, rsa.RSAPublicKey) and public.key_size == 2048)
    n = public.public_numbers()
    require(n.e == 65537)
    return hashlib.sha256(n.n.to_bytes(256, "big")).hexdigest()


@dataclass(frozen=True, repr=False)
class Verifier:
    """Provision once using an independent trusted pin, never from a received frame."""
    public: object
    trusted_pin: str

    def __post_init__(self):
        require(key_pin(self.public) == self.trusted_pin)

    def verify(self, frame, nonce, address):
        require(type(nonce) is bytes and re.fullmatch(rb"[0-9a-f]{32}", nonce)
                and type(address) is Address and address.platform == "qq_official"
                and address.umo == f"{address.instance}:FriendMessage:{address.user_openid}"
                and re.fullmatch("[A-Za-z0-9]{32}", address.user_openid)
                and ":" not in address.instance and all(type(s) is str and s and s.isprintable()
                and s.strip() == s for s in (address.cid,address.instance))
                and ((type(address.app_id) is int and address.app_id > 0) or
                     (type(address.app_id) is str and address.app_id.isprintable() and address.app_id.strip()))
                and type(frame) is bytes and len(frame) < 600)
        prefix = b" ".join((b"GD2",nonce,b"MATCH",_sha(address.umo),_scope(address))) + b" "
        require(frame.startswith(prefix))
        match = re.fullmatch(rb"([0-9]{10}) ([A-Za-z0-9+/]{342}==)\n",frame[len(prefix):])
        require(match and time.time() < int(match[1]) <= time.time() + 30)
        sig = base64.b64decode(match[2], validate=True)
        require(base64.b64encode(sig) == match[2])
        self.public.verify(sig, prefix + match[1], padding.PKCS1v15(), hashes.SHA256())


