"""One read-only test-host check. CLI has no path to a grant or a framework."""
import math
import re
import sys
import threading
import time
from dataclasses import dataclass, field


@dataclass(frozen=True, eq=False, repr=False, kw_only=True)
class Grant:
    """Trusted in-process record for one pre-screened event, never decoded from wire.

    The active single-user session owns current() and invalidates the record on
    any change. Its synchronous snapshot is (same grant, live generation, witness
    role, verified application ID, verified user OpenID, user role, current consent).
    Expiry is an absolute time.monotonic() deadline. Issue only once per challenge.
    """
    context: object
    conversations: object
    adapter: object
    client: object
    event: object
    event_role: str
    raw: object
    platform: str
    instance: str
    app_id: str | int
    user_openid: str
    umo: str
    cid: str
    message_id: str
    generation: int
    expires: float
    nonce: bytes
    current: object
    _spent: object = field(default_factory=threading.Lock, init=False)


def _exact(obj, module, name):
    # Never import or register an adapter. Missing host classes fail closed.
    return type(obj) is vars(sys.modules[module])[name]


def identity_role(event, platform):
    """A stable identity observation only. Never copy command permissions into a receipt."""
    role = getattr(event, "role", None)
    if type(role) is not str or type(event.get_extra("activated_handlers")) is not list:
        return None
    if role == "member" or (platform == "qq_official" and role == "admin"):
        return role
    return None


def _live(g, *, allow_missing_cid=False):
    if not all(type(s) is str and s and s.strip() == s and s.isprintable() for s in
               (g.platform, g.instance, g.user_openid, g.umo, ("-" if allow_missing_cid and g.cid is None else g.cid), g.message_id)):
        return False
    if not ((type(g.app_id) is int and g.app_id > 0) or (type(g.app_id) is str
            and g.app_id and g.app_id.strip() == g.app_id and g.app_id.isprintable())):
        return False
    if (type(g.generation) is not int or g.generation < 1 or type(g.expires) is not float
            or not math.isfinite(g.expires) or time.monotonic() >= g.expires):
        return False
    active, epoch, role, app, user, user_role, authorized = g.current()
    if not (active is g and type(epoch) is int and epoch == g.generation
            and type(role) is str and role == "local-owner-approved" and authorized is True
            and type(app) is type(g.app_id) and app == g.app_id
            and type(user) is str and user == g.user_openid
            and type(user_role) is str and user_role == "selected-c2c-user"):
        return False

    base = "astrbot.core.platform."
    ws = base + "sources.qqofficial.qqofficial_platform_adapter"
    if g.platform == "qq_official":
        am, ac = ws, "QQOfficialPlatformAdapter"
        em, ec = base + "sources.qqofficial.qqofficial_message_event", "QQOfficialMessageEvent"
    elif g.platform == "qq_official_webhook":
        am, ac = base + "sources.qqofficial_webhook.qo_webhook_adapter", "QQOfficialWebhookPlatformAdapter"
        em, ec = base + "sources.qqofficial_webhook.qo_webhook_event", "QQOfficialWebhookMessageEvent"
    else:
        return False
    e, a, raw = g.event, g.adapter, g.raw
    if not (_exact(g.context, "astrbot.core.star.context", "Context")
            and g.context.conversations is g.conversations
            and _exact(g.conversations, "astrbot.core.conversation_mgr", "ConversationManager")
            and _exact(e, em, ec) and _exact(a, am, ac) and _exact(g.client, am, "botClient")
            and (_exact(raw, "botpy.message", "C2CMessage") or _exact(raw, ws, "PatchedC2CMessage"))
            and e.bot is a.client is g.client and g.client.platform is a
            and type(a.appid) is type(g.app_id) and a.appid == g.app_id):
        return False
    msg, meta, session = e.message_obj, e.platform_meta, e.session
    friend = vars(sys.modules[base + "message_type"])["MessageType"].FRIEND_MESSAGE
    if not (_exact(msg, base + "astrbot_message", "AstrBotMessage") and msg.raw_message is raw
            and _exact(meta, base + "platform_metadata", "PlatformMetadata")
            and _exact(session, base + "message_session", "MessageSession")
            and meta.name == g.platform and meta.id == session.platform_id == session.platform_name == g.instance
            and a.meta().name == g.platform and a.meta().id == g.instance
            and type(g.event_role) is str and identity_role(e, g.platform) == g.event_role
            and msg.type is session.message_type is friend
            and msg.group is None and msg.group_id == "" and msg.message_id == raw.id == g.message_id
            and raw.author.user_openid == msg.sender.user_id == msg.session_id == session.session_id
            == g.user_openid and e.unified_msg_origin == g.umo):
        return False
    # SDK authors may only expose user_openid. The independent user witness is mandatory.
    author = getattr(raw, "raw_data", {}).get("author", {})
    accepted = ((not hasattr(raw.author, "bot") or raw.author.bot is False)
            and ("bot" not in author or author["bot"] is False)
            and ("user_openid" not in author or author["user_openid"] == g.user_openid))
    return accepted and time.monotonic() < g.expires


