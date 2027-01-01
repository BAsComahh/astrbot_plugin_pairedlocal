"""Independent ordinary user events. AstrBot owns conversation selection and storage."""
import asyncio
import re
import secrets
import time

from astrbot.api.message_components import Plain, Reply
from astrbot.api.platform import AstrBotMessage, AstrMessageEvent, MessageMember, MessageType
from astrbot.core.platform.astr_message_event import current_message_event
from astrbot.core.star.filter.regex import RegexFilter
from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.filter.command_group import CommandGroupFilter
from astrbot.core.star.star_handler import EventType, star_handlers_registry
from astrbot.core.utils.active_event_registry import active_event_registry
from . import access
from .box import Snapshot

from .box import load, need, path, save

DEVICE = "solo-device"
STATE = "solo-state"
REQUEST = "solo-request"
WORK = "solo-work"
KEY = re.compile(r"[0-9a-f]{32}")


def text_provider(config):
    """Guard native model tools too, including the SDK's nested extra_body format."""
    if any(config.get(k) for k in ("gm_native_coderunner", "gm_native_search", "gm_url_context",
                                  "gm_resp_image_modal", "xai_native_search")):
        return False
    body = config.get("custom_extra_body") or {}
    for _ in range(5):  # openai_source unwraps at most four extra_body levels
        if not isinstance(body, dict) or any(body.get(k) for k in (
                "tools", "tool_choice", "functions", "function_call", "plugins", "search_parameters",
                "web_search_options", "cached_content", "cachedContent", "previous_response_id",
                "conversation", "messages", "input")):
            return False
        if "extra_body" not in body:
            return True
        body = body["extra_body"]
    return False


class IndependentInput(AstrMessageEvent):
    """A local platform message, with the host's normal plugin selection and no QQ transport."""

    def __init__(self, solo, text):
        m = AstrBotMessage()
        m.type = MessageType.FRIEND_MESSAGE
        m.session_id = "local_session"
        m.sender = MessageMember("solo-" + solo.sid, "桌宠 · 独立聊天")
        m.self_id = "local-receiver"
        m.raw_message = None
        m.message_id = "local-" + secrets.token_hex(16)
        m.message_str, m.message = text, [Plain(text)]
        super().__init__(text, m, solo.owner.local.meta(), m.session_id)
        need(self.unified_msg_origin == solo.source)
        self.set_extra("_api_key_allow_admin_role", False)
        self.set_extra("paired_local_origin", solo.source)
        self.set_extra("enable_streaming", False)
        self.set_extra("enable_reasoning", False)
        self.should_call_llm(True)  # Block default generation until after the normal access checks.
        self.solo, self.text = solo, text
        self.entered = self.admitted = self.waited = self.completed = False
        self.replies = []
        self.failed = ""

    async def send(self, message):
        # No adapter lookup, mirror permission or proactive send on this path.
        try:
            self.solo.check(self)
            if message.chain and type(message.chain[0]) is Reply:
                need(message.chain[0] == Reply(id=self.message_obj.message_id))
                message = message.derive(message.chain[1:])
            self.replies.append(self.solo.plain(message))
            need(len("\n".join(self.replies).encode()) < 12000)
            await super().send(message)
        except Exception:
            self.reject("SOLO_POLICY")
            raise

    def reject(self, code):
        self.failed = code
        self.stop_event()


class Solo:
    """A one-use local mailbox. Only a stable sender identity persists here between turns."""

    def __init__(self, owner, source, name, plain):
        self.owner, self.source, self.name, self.plain = owner, source, name, plain
        self.epoch = secrets.token_hex(16)
        self.slot = secrets.token_hex(16)
        self.sid = self.rid = self.answer = self.error = ""
        self.task = self.pending = self.cid = None
        self.last_write = self.until = 0
        self.snapshot = Snapshot(STATE, WORK)
        self.phase = "bound"

    def start(self):
        try:
            if not path(DEVICE).exists():
                save(DEVICE, dict(id=secrets.token_hex(16)))
            self.sid = load(DEVICE)["id"]
            need(KEY.fullmatch(self.sid))
            if path(WORK).exists() or path(REQUEST).exists():
                self.phase, self.error = "unknown", "INTERRUPTED"
                path(REQUEST).unlink(missing_ok=True)
        except Exception:
            self.phase, self.error = "unknown", "SOLO_STORAGE"
            self.sid = ""
        self.snapshot.publish(self)

    def write(self):
        save(STATE, dict(host=self.epoch, slot=self.slot, binding=self.sid, phase=self.phase,
                         label="独立聊天", last=self.rid, reply=self.answer, error=self.error,
                         time=int(time.time()), code="", until=0))
        self.last_write = time.monotonic()

    async def close(self):
        if self.pending:
            self.pending.stop_event()
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        path(STATE).unlink(missing_ok=True)

    def owns(self, event):
        return (event is self.pending and not self.owner.dead and self.sid
                and self.phase == "busy" and event.solo is self and not event.failed)

    def check(self, event):
        need(self.owns(event) and event.admitted and event._execution_active
             and current_message_event.get() is event and event.event_kind == "message"
             and event.get_sender_id() == "solo-" + self.sid and event.role == "member"
             and event.unified_msg_origin == self.source and event.is_private_chat()
             and event.get_platform_id() == self.owner.local.meta().id
             and event.get_platform_name() == "paired_local"
             and active_event_registry._events.get(self.source) == {event})
        if self.cid:
            need(self.owner.context.conversations.session_conversations.get(self.source) == self.cid)

    def admit(self, event):
        try:
            need(not event.admitted and event.is_at_or_wake_command
                 and event.message_str == event.text and not event.get_extra("_consumed_wake_prefix")
                 and not event.get_extra("handlers_parsed_params"))
            handlers = event.get_extra("activated_handlers")
            need(handlers and handlers[0].handler_module_path == type(self.owner).__module__
                 and handlers[0].handler_name == "first")
            need(not any(isinstance(f, (CommandFilter, CommandGroupFilter, RegexFilter))
                         for handler in handlers for f in handler.event_filters))
            event.admitted = True
            self.check(event)
            self.owner.text_only(event, independent=True)
            event.should_call_llm(False)
        except Exception:
            event.reject("SOLO_POLICY")

    async def providers_ok(self, event=None):
        ctx = self.owner.context
        cfg = ctx.get_config(umo=self.source)
        model = cfg["agent"].get("config", {}).get("model", {})
        primary = await ctx.get_using_provider_async(self.source)
        if not primary:
            return False
        ids = list(model.get("fallback_provider_ids") or [])
        if event and event.get_extra("selected_provider"):
            ids.append(event.get_extra("selected_provider"))
        candidates = [primary] + [ctx.get_provider_by_id(pid) for pid in ids if pid]
        return all(provider and text_provider(provider.provider_config) for provider in candidates)

    async def before_request(self, event, req):
        req.func_tool = None
        try:
            self.check(event)
            if not await self.providers_ok(event):
                event.reject("SOLO_PROVIDER")
                return
            self.check(event)
            need(event.waited and not event.completed and not req.tool_calls_result
                 and not req.image_urls and not req.audio_urls and req.conversation)
            conv = req.conversation
            need(conv.user_id == self.source and conv.cid and conv.cid != getattr(self.owner, "cid", None)
                 and self.owner.context.conversations.session_conversations.get(self.source) == conv.cid
                 and (not self.cid or self.cid == conv.cid))
            self.cid = conv.cid
        except Exception:
            event.reject("SOLO_SESSION")

    async def generate(self, text):
        ctx = self.owner.context
        cfg = ctx.get_config(umo=self.source)
        settings = cfg["platform_settings"]
        if not access.permits(settings, self.source):
            return "LOCAL_NOT_ALLOWED"
        plugins = cfg.get("plugin_set", ["*"])
        if ("*" not in plugins and self.name not in plugins) or self.name in cfg.get("disabled_plugins", []):
            return "PLUGIN_DISABLED"
        if (not isinstance(text, str) or not text or text.strip() != text
                or len(text.encode("utf-16-le")) > 4000 or re.search(r"[\x00-\x08\x0b-\x1f]", text)
                or text.startswith(("/", "!", "／", "GD配对-"))
                or any(p and text.startswith(p) for p in cfg["wake_prefix"])):
            return "TEXT_ONLY"
        conflict = access.conflict(self.source)
        if conflict:
            return conflict
        if self.owner.phase in ("busy", "pairing"):
            return "SESSION_BUSY"
        if any(p.meta().id == self.owner.local.meta().id for p in ctx.platform_manager.platform_insts):
            return "SOLO_COLLISION"
        if settings.get("friend_message_needs_wake_prefix") or "solo-" + self.sid in cfg["admins_id"]:
            return "SOLO_POLICY"
        if not cfg["provider_settings"].get("enable", True) or cfg["agent"].get("runtime", "astrbot") != "astrbot":
            return "SOLO_PROVIDER"
        if not await self.providers_ok():
            return "SOLO_PROVIDER"
        # Model/persona/LM, conversation creation and history are all resolved by the native pipeline.
        cm = ctx.conversations
        self.cid = await cm.get_curr_conversation_id(self.source)
        if self.cid:
            snapshot = await cm.db.conversation_store.read(self.cid, include_history=False)
            if (not snapshot or snapshot.conversation.umo != self.source
                    or self.cid == getattr(self.owner, "cid", None)):
                return "SOLO_SESSION"
        for kind, pos in ((EventType.AdapterMessageEvent, 0), (EventType.OnLLMRequestEvent, -1),
                          (EventType.OnDecoratingResultEvent, -1)):
            chain = star_handlers_registry.get_handlers_by_event_type(kind)
            if not chain or chain[pos].handler_module_path != type(self.owner).__module__:
                return "SOLO_POLICY"
        if (self.owner.dead or active_event_registry._events.get(self.source)
                or ctx.agent._runtimes["astrbot"].active_turn(self.source)):
            return "SESSION_BUSY"
        conflict = access.conflict(self.source)
        if conflict:
            return conflict
        self.pending = event = IndependentInput(self, text)
        try:
            self.owner.local.commit_event(event)
            while not event.entered or event._execution_active:
                if not event.entered and event.is_stopped() and not event._execution_active:
                    return "HOST_STOPPED"
                await asyncio.sleep(.04)
            if event.failed or not event.admitted:
                if not event.waited:
                    return event.failed or "SOLO_POLICY"
                raise RuntimeError("Unconfirmed execution")
            need(self.owns(event) and event.completed and event.replies and self.cid
                 and await cm.get_curr_conversation_id(self.source) == self.cid)
            self.answer = "\n".join(event.replies)
            self.until = time.monotonic() + 60
            return ""
        finally:
            if not event.entered or event._execution_active:
                event.stop_event()
            self.pending = None

    def command(self):
        req = load(REQUEST)
        if (req.get("host") != self.epoch or req.get("slot") != self.slot
                or req.get("binding") != self.sid or not self.sid):
            path(REQUEST).unlink()
            return
        self.slot = secrets.token_hex(16)
        self.rid = req["rid"] if KEY.fullmatch(req["rid"]) else ""
        self.answer = ""
        if (not self.rid or abs(time.time() - req["time"]) >= 12 or req.get("mirror") is not False
                or set(req) != {"host", "slot", "binding", "rid", "op", "text", "time", "mirror"}):
            path(REQUEST).unlink()
            self.error = "REFUSED"
        elif self.phase == "unknown":
            path(REQUEST).unlink()
            if req["op"] == "solo_ack" and req["text"] == "":
                path(WORK).unlink(missing_ok=True)
                self.phase, self.error = "bound", ""
        elif req["op"] != "solo_send":
            path(REQUEST).unlink()
            self.error = "REFUSED"
        else:
            path(REQUEST).rename(path(WORK))
            self.phase, self.error = "busy", ""
            if not self.snapshot.publish(self):
                # No event or provider invocation yet. Consume the slot even on failure.
                self.phase, self.error = "bound", "IPC_WRITE"
                self.snapshot.publish(self, release=True)
                return
            self.task = asyncio.create_task(asyncio.wait_for(self.generate(req["text"]), 150))
            return
        self.snapshot.publish(self)

    def tick(self):
        try:
            if self.answer and time.monotonic() > self.until:
                self.answer = ""
                if self.snapshot.dirty:
                    self.phase, self.error = "unknown", "INTERRUPTED"
            if self.task and self.task.done():
                task, self.task = self.task, None
                try:
                    self.error = task.result()
                    self.phase = "bound"
                except (Exception, asyncio.CancelledError):
                    self.phase, self.error, self.answer = "unknown", "UNKNOWN", ""
                self.snapshot.publish(self, release=self.phase == "bound")
            elif self.snapshot.dirty:
                self.snapshot.publish(self)
            elif self.sid and not self.task and path(REQUEST).exists():
                self.command()
            elif time.monotonic() - self.last_write > 2:
                self.snapshot.publish(self)
        except Exception:
            # Preserve a valid device id. A fresh slot invalidates the unread request.
            self.slot = secrets.token_hex(16)
            self.phase, self.error, self.answer = "unknown", "SOLO_STORAGE", ""
            self.snapshot.publish(self)
