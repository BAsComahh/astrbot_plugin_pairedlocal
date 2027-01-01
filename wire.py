"""Host-only single C2C submission. SDK-managed auth, no message retry or fallback.

The caller serializes the turn, reserves its exact part and checks the unique
registered adapter, current UMO/CID, origin, recipient, content and lease on
every invocation of check(). A returned id means API acceptance only.
"""
import asyncio
import base64
import ctypes as ct
import inspect
import json
from json import JSONDecodeError
import re
import secrets
import sys
import time
from types import SimpleNamespace

import aiohttp
from aiohttp import ClientConnectorError, ClientSession, ClientTimeout, DummyCookieJar
from botpy.api import BotAPI
from botpy.http import BotHttp, Route
from botpy.robot import Token


def transport_available():
    """Fail closed on an incompatible host without disrupting local chat."""
    try:
        version = tuple(map(int, aiohttp.__version__.split(".")))
        return (len(version) == 3 and (3, 14, 1) <= version < (4,)
                and all("middlewares" in inspect.signature(method).parameters
                        for method in (ClientSession.__init__, ClientSession._request)))
    except (AttributeError, TypeError, ValueError):
        return False


def permitted(rid):
    """The desktop owns a fresh live event for this one opt-in request only."""
    if not re.fullmatch("[0-9a-f]{32}", rid):
        return False
    kernel = ct.WinDLL("kernel32")
    kernel.OpenEventW.restype = ct.c_void_p
    handle = kernel.OpenEventW(0x00100000, False, "Local\\GovernorDesk-Mirror-" + rid)
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(ct.c_void_p(handle), 0) == 0
    finally:
        kernel.CloseHandle(ct.c_void_p(handle))


class WireError(RuntimeError):
    """An opaque failure. A reserved submission is never retried."""


class _Rejected(WireError):
    """An explicit QQ refusal, as opposed to an uncertain transport outcome."""


def _require(ok):
    if not ok:
        raise WireError("c2c rejected")


def _message_id(value):
    # QQ specifies an opaque string, not a base64 alphabet or a 256-char cap.
    # Keep it transient. The receipt has a 64 KiB limit and the ID is never used as a URL.
    return (type(value) is str and bool(value) and value.isprintable()
            and not any(c.isspace() for c in value)
            and not value.startswith(("REFIDX_", "fixture_", "local:", "local-", "lab:")))


def _invalid_number(_):
    raise WireError()


def _unique(fields):
    obj = dict(fields)
    _require(len(obj) == len(fields))
    return obj


# Only static field names and JSON types may leave the parser. Even an arbitrary
# JSON key can carry a private value, so collapse unrecognised keys by type.
_RECEIPT_FIELDS = frozenset(("id", "timestamp", "ext_info", "ref_idx", "data", "message",
                             "err_code", "errcode", "code", "error", "errors", "msg_id",
                             "message_id", "result", "status", "success",
                             "file_uuid", "file_info", "ttl"))


def _shape(obj, nested=False):
    if type(obj) is not dict:
        return {str:"string", bool:"boolean", int:"integer", float:"number",
                list:"array", type(None):"null"}[type(obj)]
    result = {}
    for key, value in obj.items():
        kind = "object" if type(value) is dict else _shape(value)
        if key not in _RECEIPT_FIELDS:
            result["other_" + kind] = kind
        elif not nested and key in ("data", "ext_info", "result") and kind == "object":
            result[key] = _shape(value, True)
        else:
            result[key] = kind
    return result


async def _response(response, url, detail):
    detail["stage"] = "http"
    _require(str(response.url) == url and not response.history)
    _require(type(response.status) is int and 100 <= response.status <= 599)
    detail["http"] = response.status
    detail["stage"] = "content_type"
    _require(response.content_type == "application/json")
    detail["stage"] = "read_body"
    raw = bytearray()
    async for chunk in response.content.iter_chunked(8192):
        if len(raw) + len(chunk) > 65536:
            detail["stage"] = "size_limit"
            raise WireError()
        raw.extend(chunk)
    detail["stage"] = "decode_json"
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_invalid_number)
    detail["shape"] = _shape(obj)
    detail["stage"] = "root_type"
    _require(type(obj) is dict)
    for field in ("err_code", "code", "errcode"):
        if field in obj:
            n = obj[field]
            detail["stage"] = "status_code"
            if type(n) is int and 0 < n < 100_000_000:
                detail.update(stage="qq_error", qq=n)
                if ((response.status == 200 or 400 <= response.status < 500)
                        and response.status != 408 and obj.get("success") is not True
                        and not obj.keys() & {"id", "file_uuid", "file_info", "msg_id", "message_id"}):
                    raise _Rejected()
            _require(type(n) is int and n == 0)
    detail["stage"] = "http_status"
    _require(response.status == 200)
    detail["stage"] = "error_field"
    _require(not obj.keys() & {"error", "errors", "status"} and obj.get("success", True) is True)
    return obj


async def _receipt(response, url, detail):
    obj = await _response(response, url, detail)
    detail["stage"] = "unexpected_file_receipt"
    _require(not obj.keys() & {"file_uuid", "file_info", "ttl"})
    detail["stage"] = "missing_id"
    _require("id" in obj)
    detail["stage"] = "invalid_id"
    _require(_message_id(obj["id"]))
    # Compare only validation outcomes, never retain the identifier.
    detail["id_policy"] = ("legacy" if re.fullmatch(r"[A-Za-z0-9_+./-]{1,256}={0,2}", obj["id"])
                           else "opaque")
    detail["stage"] = "id_received"
    return obj["id"]


async def _upload_receipt(response, url, detail):
    obj = await _response(response, url, detail)
    # /files was explicitly sent with srv_send_msg=false. A nonempty id
    # could mean direct delivery. Never follow that with another message.
    detail["upload_http"] = detail["http"]
    detail["stage"] = "upload_message_id"
    detail["upload_id_state"] = ("absent" if "id" not in obj else
                                 "empty" if obj["id"] == "" else
                                 "nonempty" if type(obj["id"]) is str else "invalid")
    _require(detail["upload_id_state"] in ("absent", "empty"))
    _require(not obj.keys() & {"msg_id", "message_id", "timestamp", "ext_info"})
    _require(obj.get("srv_send_msg", False) is False)
    detail["stage"] = "upload_receipt"
    for field in ("file_uuid", "file_info"):
        value = obj.get(field)
        _require(type(value) is str and value.isprintable() and value and not any(c.isspace() for c in value))
    _require(type(obj.get("ttl")) is int and 0 <= obj["ttl"] <= 0x7fffffff)
    return {key: obj[key] for key in ("file_uuid", "file_info", "ttl")}


def _identity(address):
    return (address.platform,address.instance,address.app_id,address.user_openid,address.umo,address.cid)


def _capture(adapter, address):
    # Use only already-loaded classes. Do not start or register an adapter.
    module = sys.modules["astrbot.core.platform.sources.qqofficial.qqofficial_platform_adapter"]
    _require(type(adapter) is module.QQOfficialPlatformAdapter)
    target = _identity(address)
    platform, instance, app, user, umo, cid = target
    _require(platform == "qq_official" and type(instance) is str and instance and ":" not in instance
             and type(user) is str and re.fullmatch("[A-Za-z0-9]{32}",user)
             and umo == f"{instance}:FriendMessage:{user}" and type(cid) is str and cid
             and ((type(app) is str and app.strip()) or (type(app) is int and app > 0)))
    client = adapter.get_client()
    _require(type(client) is module.botClient)
    api, http = client.api, client.http
    _require(type(api) is BotAPI and type(http) is BotHttp and api._http is http)
    token, connection = http._token, client._connection

    def ready(*, authenticated=True):
        _require(_identity(address) == target
                 and adapter.get_client() is adapter.client is client and client.platform is adapter
                 and adapter.meta().id == instance and adapter.meta().name == platform
                 and type(adapter.appid) is type(app) and adapter.appid == app
                 and not client.is_shutting_down and not client.is_closed()
                 and client._connection is connection and connection is not None
                 and client._active_websockets and client.api is api and client.http is api._http is http
                 and not http.is_sandbox and http._token is token and type(token) is Token
                 and type(token.app_id) is type(app) and token.app_id == app)
        if authenticated:
            # botpy rebuilds the envelope in check_session. Never read its bearer value.
            envelope = http._headers
            _require(type(token.expires_in) is int and token.expires_in > time.time()+8
                     and type(envelope) is dict and envelope.keys() == {"Authorization","X-Union-Appid"}
                     and envelope["X-Union-Appid"] == app)

    ready(authenticated=False)
    return ready, http


class _Once:
    """Bind exactly one SDK request to one recipient, endpoint and body."""

    def __init__(self, user, body, http, guard, detail, *, phase=None, recheck=None, deadline=None):
        self.user, self.body = user, body
        self.http, self.guard, self.detail = http, guard, detail
        self.phase, self.recheck, self.deadline = phase, recheck, deadline
        self.started = None
        self.used = False

    async def request(self, route, *, json):
        # The stock upload helper retries OSError, TimeoutError, SDK errors and
        # None results. Neither a retryable exception nor None may escape here.
        try:
            _require(not self.used)
            self.used = True
            return await self._post(route, json)
        except asyncio.CancelledError:
            raise asyncio.CancelledError() from None
        except _Rejected:
            if self.phase:
                self.detail[self.phase] = "rejected"
        except ClientConnectorError:
            if self.detail["stage"] == "transport":
                self.detail["stage"] = "connect_failed"
        except asyncio.TimeoutError:
            if self.detail["stage"] in ("transport", "http", "receipt"):
                self.detail["stage"] = "timeout"
        except Exception:
            pass
        raise WireError()

    async def _post(self, route, payload):
        detail, http = self.detail, self.http
        upload = self.phase == "upload"
        endpoint = "files" if upload else "messages"
        path = "/v2/users/" + self.user + "/" + endpoint
        url = "https://api.bot.qq.com" + path
        detail["stage"] = "route"
        _require(type(route) is Route and route.method == "POST" and not route.is_sandbox
                 and route.path == "/v2/users/{openid}/" + endpoint
                 and route.parameters == {"openid": self.user}
                 and route.url in (url, "https://api.sgroup.qq.com" + path)
                 and {k:v for k,v in payload.items() if v is not None} == dict(self.body, openid=self.user))
        body = self.body
        if upload:
            # The stock helper omits file_name on binary uploads. Supply a
            # constant extension-matched name only after checking its payload.
            _require(payload.get("srv_send_msg") is False and body.get("srv_send_msg") is False)
            body = dict(body, file_name={1: "reply.png", 3: "reply.silk"}[body["file_type"]])
        async with ClientSession(timeout=ClientTimeout(total=5, ceil_threshold=6), trust_env=False,
                                 cookie_jar=DummyCookieJar(), middlewares=(),
                                 trace_configs=[], raise_for_status=False) as session:
            # Use BotHttp for SDK session refresh only. Its request() can log
            # headers and retry. Never copy the recipient into the wire body.
            detail["stage"] = "sdk_session"
            self.guard(authenticated=False)
            try:
                async with asyncio.timeout(3):
                    await http.check_session()
            except asyncio.TimeoutError:
                detail["stage"] = "sdk_timeout"
                raise
            detail["stage"] = "before_post"
            self.guard()
            if self.recheck is not None:
                _require(await self.recheck() is True)
                self.guard()
            envelope = http._headers
            now = time.monotonic()
            _require(self.deadline is None or now < self.deadline)
            self.started = now
            if self.phase:
                detail[self.phase] = "unknown"
            detail["stage"] = "transport"
            async with session.request("POST", url, headers=envelope, json=body, ssl=True,
                                       allow_redirects=False, middlewares=()) as response:
                try:
                    parse = _upload_receipt if upload else _receipt
                    result = await parse(response, url, detail)
                except Exception as exc:
                    detail["exception"] = {
                        WireError: "validation", _Rejected: "validation", JSONDecodeError: "json",
                        UnicodeDecodeError: "encoding", RecursionError: "depth",
                        asyncio.TimeoutError: "timeout", ValueError: "value",
                    }.get(type(exc), "read")
                    raise
        if upload:
            detail["upload"] = "ok"
        detail["stage"] = "id_recheck"
        # Keep checking identity, binding and authorization. The eight-second
        # freshness margin is a pre-submit guard, not a condition on a receipt.
        self.guard(authenticated=False)
        return result


def _target(adapter, address, check):
    _require(check() is True)
    ready, http = _capture(adapter, address)

    def guard(*, authenticated=True):
        _require(check() is True and adapter.meta().support_proactive_message is True)
        ready(authenticated=authenticated)

    guard(authenticated=False)
    return address.user_openid, http, guard


async def send_once(adapter, address, text, *, check, detail, recheck):
    """One plain C2C submission with an opaque, validated acknowledgement."""
    detail.pop("message", None)
    try:
        if not transport_available():
            detail["stage"] = "transport_unsupported"
            return "skipped"
        detail["stage"] = "preflight"
        _require(callable(recheck) and type(text) is str and text.strip() and "\0" not in text
                 and len(text.encode("utf-8")) <= 4096)
        detail["stage"] = "adapter"
        user, http, guard = _target(adapter, address, check)
        body = {"msg_type": 0, "content": text, "msg_seq": secrets.randbelow(10000)+1}
        once = _Once(user, body, http, guard, detail, phase="message", recheck=recheck)
        result = await BotAPI(once).post_c2c_message(openid=user, **body)
        _require(once.started is not None and _message_id(result))
        detail.update(stage="accepted", message="accepted")
        return "accepted"
    except asyncio.CancelledError:
        raise asyncio.CancelledError() from None
    except Exception:
        return detail.get("message", "skipped")


async def send_media_once(adapter, address, text, reply, *, check, detail, recheck):
    """Upload one validated reply without sending, then submit at most one C2C message."""
    detail.pop("upload", None)
    detail.pop("message", None)
    try:
        if not transport_available():
            detail["stage"] = "transport_unsupported"
            return "media_local"
        from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import QQOfficialMessageEvent
        from astrbot.core.utils.media_utils import MediaResolver

        detail["stage"] = "preflight"
        _require(type(text) is str and "\0" not in text and callable(recheck))
        user, http, guard = _target(adapter, address, check)
        kind, data = reply["kind"], reply["data"]
        _require(kind in ("image", "audio") and type(data) is str and 0 < len(data) <= 1398104)
        raw = base64.b64decode(data, validate=True)
        _require(0 < len(raw) <= 1 << 20)
        if kind == "audio":
            detail["stage"] = "silk"
            _require(raw[:4] == b"RIFF" and raw[8:12] == b"WAVE")
            silk = await MediaResolver("base64://" + data, media_type="audio",
                                       default_suffix=".wav").to_bytes(target_format="tencent_silk")
            _require(silk.startswith(b"\x02#!SILK_V3") and 10 < len(silk) <= 1 << 20)
            data = base64.b64encode(silk).decode("ascii")
        else:
            _require(raw.startswith(b"\x89PNG\r\n\x1a\n"))

        guard(authenticated=False)
        file_type = 1 if kind == "image" else 3
        upload = _Once(user, {"file_data": data, "file_type": file_type, "srv_send_msg": False},
                       http, guard, detail, phase="upload", recheck=recheck)
        helper = SimpleNamespace(bot=SimpleNamespace(api=BotAPI(upload)))
        media = await QQOfficialMessageEvent.upload_group_and_c2c_image(helper, data, file_type, openid=user)
        _require(detail.get("upload") == "ok" and upload.started is not None)
        # Measure TTL conservatively from the start of the upload, including
        # network time and the second SDK session and conversation checks.
        deadline = upload.started + media["ttl"] if media["ttl"] else None
        guard()
        body = {"msg_type": 7, "media": media, "msg_seq": secrets.randbelow(10000)+1}
        if text.strip() and len(text.encode("utf-8")) <= 4096:
            body["content"] = text
        message = _Once(user, body, http, guard, detail, phase="message",
                        recheck=recheck, deadline=deadline)
        result = await BotAPI(message).post_c2c_message(openid=user, **body)
        _require(message.started is not None and _message_id(result))
        detail.update(stage="accepted", message="accepted")
        return "media_accepted" if "content" in body else "media_only"
    except asyncio.CancelledError:
        raise asyncio.CancelledError() from None
    except Exception:
        if "message" in detail:
            return "media_rejected" if detail["message"] == "rejected" else "media_unknown"
        return {"ok": "upload_stopped", "rejected": "upload_rejected",
                "unknown": "upload_unknown"}.get(detail.get("upload"), "media_local")
