"""OneBot v11 direct friends on a dedicated, authenticated reverse WS.

Only use the adapter's existing client. No listener, group routing, CQ strings,
account credentials in the mailbox, or attempts to resend ambiguous results.
"""
import asyncio
import re
import time

from aiocqhttp import Event
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_platform_adapter import AiocqhttpAdapter
from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import AiocqhttpMessageEvent

from .box import digest, need
from .receipt import Address

PLATFORM = "aiocqhttp"
TARGET = re.compile(r"[^:\s\x00-\x1f]{1,80}:FriendMessage:([1-9][0-9]{0,18})")


def target(value):
    match = TARGET.fullmatch(value)
    return bool(match and int(match[1]) < 2**63)


def message_id(value):
    return type(value) is int and -(2**31) <= value < 2**31 and value != 0


def adapter(p):
    return type(p) is AiocqhttpAdapter and p.meta().name == PLATFORM


def connection(p):
    # The public API has no unambiguous "who am I" without first knowing the
    # specific self_id. Read the stock 4.30.5 transport inventory, fail closed
    # if it changes. All actions below go through the normal SDK call_action.
    need(adapter(p))
    bot = p.get_client()
    need(bot is p.bot and bool(bot._access_token) and not bot._api._http_api._api_root)
    (key, ws), = bot._wsr_api_clients.items()
    (events,) = bot._wsr_event_clients
    need(ws is events and re.fullmatch("[1-9][0-9]{0,18}", key) and int(key) < 2**63
         and ws.headers.get("X-Self-ID") == key
         and ws.headers.get("X-Client-Role", "").lower() == "universal")
    return int(key), ws


def plain(value, code):
    return (value == code or value == [{"type": "text", "data": {"text": code}}])


class Channel:
    def __init__(self, p, umo, cid):
        need(target(umo))
        self.adapter = p
        self.account, self.ws = connection(p)
        self.bot = p.get_client()
        self.peer = int(umo.split(":")[2])
        need(self.account != self.peer and p.meta().id == umo.split(":")[0])
        self.address = Address(cid, p.meta().id, self.account, PLATFORM, str(self.peer), umo)

    def current(self):
        key, ws = connection(self.adapter)
        need(ws is self.ws and key == self.account and self.adapter.get_client() is self.bot
             and self.adapter.meta().id == self.address.instance)

    async def login(self):
        self.current()
        async with asyncio.timeout(2):
            data = await self.bot.call_action("get_login_info", self_id=self.account)
        self.current()
        need(isinstance(data, dict) and type(data.get("user_id")) is int
             and data["user_id"] == self.account)

    def incoming(self, event, code, started):
        self.current()
        need(type(event) is AiocqhttpMessageEvent and event.bot is self.bot
             and event.get_platform_id() == self.address.instance
             and event.get_platform_name() == PLATFORM
             and event.get_self_id() == str(self.account)
             and event.get_sender_id() == event.get_session_id() == str(self.peer)
             and event.unified_msg_origin == self.address.umo and not event.get_group_id()
             and event.is_private_chat() and event.message_str == code)
        raw = event.message_obj.raw_message
        need(type(raw) is Event and raw.get("post_type") == "message"
             and raw.get("message_type") == "private" and raw.get("sub_type") == "friend"
             and not raw.get("group_id") and raw.get("self_id") == self.account
             and raw.get("user_id") == raw["sender"]["user_id"] == self.peer
             and all(type(x) is int for x in (raw["self_id"], raw["user_id"], raw["sender"]["user_id"], raw["time"]))
             and int(started) <= raw["time"] <= time.time()
             and message_id(raw.get("message_id")) and str(raw["message_id"]) == event.message_obj.message_id
             and type(raw.get("message")) is list and plain(raw["message"], code)
             and raw.get("raw_message", code) == code)
        return raw["message_id"], raw["time"]

    async def prove(self, event, code, started, check, seen, scope):
        key, stamp = self.incoming(event, code, started)
        identity = (PLATFORM, self.account, self.peer, key)
        need(identity not in seen)
        seen.add(identity)
        await self.login()
        check()
        # Only re-read the exact one-time challenge, never a conversation.
        async with asyncio.timeout(2):
            row = await self.bot.call_action("get_msg", self_id=self.account, message_id=key)
        check()
        need(self.incoming(event, code, started) == (key, stamp)
             and row["message_type"] == "private" and row.get("sub_type", "friend") == "friend"
             and not row.get("group_id") and message_id(row["message_id"]) and row["message_id"] == key
             and type(row["time"]) is int and row["time"] == stamp
             and type(row["sender"]["user_id"]) is int and row["sender"]["user_id"] == self.peer
             and row.get("user_id", self.peer) == self.peer and row.get("self_id", self.account) == self.account
             and plain(row["message"], code))
        return digest(f"onebot-v11:{scope}:{key}:{stamp}:{code}".encode())

    async def mirror(self, text, allowed):
        # Check the same connection again after the read-only identity call.
        # No task creation or extra await between the final permission and SDK.
        try:
            if not text.strip() or len(text.encode()) > 4096 or not allowed():
                return "skipped"
            await self.login()
            if not allowed():
                return "skipped"
            self.current()
        except Exception:
            return "skipped"
        try:
            async with asyncio.timeout(3):
                data = await self.bot.call_action(
                    "send_private_msg", self_id=self.account, user_id=self.peer,
                    message=[{"type": "text", "data": {"text": text}}])
            self.current()
            if isinstance(data, dict) and message_id(data.get("message_id")):
                return "accepted"
        except Exception:
            pass
        return "unknown"
