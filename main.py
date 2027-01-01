"""Paired Local · one Windows account, one consented QQ private session."""
import re
import asyncio
import secrets
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from astrbot import __version__
from astrbot.api.event import filter
from astrbot.api.message_components import Plain, Image, Record, Video, File
from astrbot.api.platform import (
    AstrBotMessage, AstrMessageEvent, MessageMember, MessageType, Platform, PlatformMetadata,
)
from astrbot.api.star import Star
from astrbot.core.config.runtime import current_message_config
from astrbot.core.config.snapshot import AstrBotConfigSnapshot
from astrbot.core.platform.astr_message_event import current_message_event
from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import QQOfficialMessageEvent
from astrbot.core.platform.sources.qqofficial.qqofficial_platform_adapter import QQOfficialPlatformAdapter
from astrbot.core.star.star_handler import EventType, star_handlers_registry
from astrbot.core.utils.active_event_registry import active_event_registry
from . import access
from .box import Snapshot
from astrbot.core.utils.plugin_scope import current_plugin_id
from . import media, onebot, pairing, routing, scoped, wire
from .replies import TextDelivery
from .solo import IndependentInput, Solo
from .receipt import Verifier, Address
from astrbot.core.agent.message import TextPart
from cryptography.hazmat.primitives.asymmetric import rsa
from .receipt import key_pin
from .box import path, load, save, lock_host, digest, need

NAME = "astrbot_plugin_pairedlocal"
LM = "astrbot_plugin_livingmemory"
METER = "astrbot_plugin_context_meter"
DEVICE = "desktop_only"
SOURCE = DEVICE + ":FriendMessage:local_session"
_owner = None


def plain(message):
    need(message and message.chain and all(type(p) is Plain for p in message.chain))
    answer = "".join(p.text for p in message.chain)
    need(answer.strip() and len(answer.encode()) < 12000)
    return answer



PAIR = re.compile(r"GD配对-[A-F0-9]{12}")
TARGET = re.compile(r"[^:\s\x00-\x1f]{1,80}:FriendMessage:[0-9A-Za-z]{32}")


class LocalInput(AstrMessageEvent):
    # The scheduler resolves its configured set again. It may narrow, never expand it.
    @property
    def plugins_name(self):
        return self._allowed

    @plugins_name.setter
    def plugins_name(self, value):
        self._meter_selected = value is None or METER in value or "*" in value
        self._allowed = [x for x in (NAME, LM) if value is None or x in value or "*" in value]

    delivery = meter = notice_task = None
    notice = ""

    async def send(self, message):
        # RespondStage catches component errors and continues. Latch a failure even if
        # another segment succeeds and the host still fires its after-send callbacks.
        try:
            self.owner.check(self)
            d = self.delivery
            need(d is not None)
            if d.sealed:
                need(self.notice_task is asyncio.current_task() and self.meter
                     and current_plugin_id.get() == self.meter and not self.notice
                     and len(message.chain) == 1 and type(message.chain[0]) is Plain
                     and not message.is_llm_result())
                text = plain(message)
                need(len(text.encode()) <= 2048)
                await super().send(message)
                self.notice = text
                return
            text = d.check_send(self, message)
            await super().send(message)
            d.sent.append(text)
        except Exception:
            self.owner.halt(self, "REPLY_PARTS")


class Local(Platform):
    """Private in-process producer on the public event queue. No public adapter or service."""
    def __init__(self, queue):
        super().__init__({"id": DEVICE}, queue)
        self.device = "local-" + secrets.token_hex(16)

    def meta(self):
        return PlatformMetadata("paired_local", "Local text", DEVICE,
                                support_streaming_message=False, support_proactive_message=False)

    async def run(self):
        return

    def message(self, owner):
        m = AstrBotMessage()
        m.type = MessageType.FRIEND_MESSAGE
        m.session_id = "local_session"
        m.sender = MessageMember(self.device, "")
        m.self_id = "local-receiver"
        m.raw_message = None
        m.message_id = "local-" + secrets.token_hex(16)
        m.message_str = owner.text
        m.message = [Plain(owner.text)]
        e = LocalInput(owner.text, m, self.meta(), m.session_id)
        need(e.unified_msg_origin == SOURCE)
        e.set_extra("paired_local_origin", SOURCE)
        e.set_extra("_api_key_allow_admin_role", False)
        e.unified_msg_origin = owner.umo
        # AstrBot 4.30.5: True suppresses the default pipeline until our guard runs.
        e.should_call_llm(True)
        e.owner = owner
        return e


class Exact(filter.CustomFilter):
    def filter(self, event, cfg):
        owner = _owner
        if type(event) is IndependentInput:
            event.entered = True
            if owner is None or not owner.solo.owns(event):
                event.stop_event()
                return False
            return True
        if type(event) is LocalInput:
            if owner is None or event is not owner.pending or not owner.live():
                event.stop_event()
                return False
            return True
        # A reserved pairing command, never use a normal chat message as consent.
        if owner is None or owner.dead or type(event) not in (QQOfficialMessageEvent, onebot.AiocqhttpMessageEvent) or not event.is_private_chat():
            return False
        if owner.phase not in ("pairing","bound","busy","unknown") or not owner.umo:
            return False
        if event.unified_msg_origin != owner.umo:
            return False
        adapter = owner.context.get_platform_inst(owner.umo.split(":")[0])
        if type(event) is onebot.AiocqhttpMessageEvent:
            return (onebot.target(owner.umo) and onebot.adapter(adapter) and event.bot is adapter.get_client()
                    and event.get_sender_id() == owner.umo.split(":")[2]
                    and PAIR.fullmatch(event.message_str) is not None)
        return (type(adapter) is QQOfficialPlatformAdapter and event.bot is adapter.client
                and event.get_sender_id() == owner.umo.split(":")[2]
                and PAIR.fullmatch(event.message_str) is not None)


class Refused(Exception):
    pass


class PairedLocal(Star):
    def __init__(self, context, config=None):
        super().__init__(context)
        self.options = config if config is not None else {}
        self.quoted, self.notice = False, ""
        self.lease = self.worker = self.pending = self.active = self.challenge = None
        self.dead = False
        self.phase = "unbound"
        self.grant = self.channel = None
        self.umo = self.code = self.rid = self.error = self.answer = ""
        self.epoch = secrets.token_hex(16)
        self.slot = secrets.token_hex(16)
        self.last_write = self.answer_until = self.deadline = 0
        self.snapshot = Snapshot("state", "work")
        self.reply_ready = False
        self.capabilities = {}
        self.inflight = self.failed = self.proof = None
        self.req = self.final = self.out = self.text = None
        self.route = self.reply_media = self.attachment = self.speech = None
        self.input_key = self.media_permit = None
        self.media_warning = ""
        self.seen = set()
        self.mirror_status = "off"
        self.mirror_detail = {}

    async def initialize(self):
        global _owner
        need(__version__ == "4.30.5" and _owner is None)
        self.lease = lock_host(NAME)
        self.solo = Solo(self, SOURCE, NAME, plain)
        try:
            self.local = Local(self.context.get_event_queue())
            _owner = self
            if path("revoke").exists():
                self.forget()
            elif path("binding").exists():
                try:
                    grant = load("binding")
                    platform = grant.get("platform", "qq_official")
                    need(grant["id"] and grant["scope"] and (
                        (platform == "qq_official" and TARGET.fullmatch(grant["umo"]))
                        or (platform == onebot.PLATFORM and onebot.target(grant["umo"]))))
                    need(re.fullmatch("local-[0-9a-f]{32}", grant["device"]) and grant["proof"])
                    self.route = grant.get("route", {"kind": routing.GOOGLE, "model": routing.LEGACY})
                    self.grant = grant
                    self.umo = grant["umo"]
                    self.phase = "bound" if self.valid() else "unknown"
                    self.local.device = grant["device"]
                    if self.phase == "unknown":
                        self.error = "EXPIRED"
                except Exception:
                    self.phase, self.error = "unknown", "BINDING_INVALID"
            for name in ("work", "request"):
                if path(name).exists():
                    # Never replay an interrupted request, even after a plugin reload.
                    if self.grant:
                        self.phase, self.error = "unknown", "INTERRUPTED"
                    else:
                        path(name).unlink()
            if self.phase == "bound":
                await self.probe_media()
            self.snapshot.publish(self)
            self.solo.start()
            self.worker = asyncio.create_task(self.watch())
        except BaseException:
            _owner = None
            self.lease.close()
            raise

    def bot_choices(self):
        # Instance IDs only. No account details or conversation enumeration.
        try:
            platforms = list(self.context.platform_manager.platform_insts)
            ids = [p.meta().id for p in platforms]
            bots, ob = [], []
            for p, name in zip(platforms, ids):
                if not (isinstance(name, str) and re.fullmatch(r"[^:\s\x00-\x1f]{1,80}", name)
                        and ids.count(name) == 1):
                    continue
                if onebot.adapter(p):
                    ob.append(name)
                elif type(p) is QQOfficialPlatformAdapter and p.meta().name == "qq_official":
                    bots.append(name)
            choices = sorted(bots + ob)[:32]
            return choices, [name for name in choices if name in ob]
        except Exception:
            return [], []

    async def probe_media(self):
        # Optional hints only. Repeat authoritative checks for every request.
        self.capabilities = {}
        if onebot.target(self.umo):
            return
        try:
            async with asyncio.timeout(2):
                provider = await self.context.get_using_provider_async(self.umo)
                if self.grant:
                    need(provider.meta().id == self.grant["provider"]
                         and routing.matches(self.grant, routing.describe(provider)))
                self.capabilities.update(image_in=routing.accepts(provider, "image"),
                                         wav_in=routing.accepts(provider, "audio"))
                await self.speech_provider()
                self.capabilities["tts_out"] = True
        except Exception:
            return

    def write(self):
        bots, ob = self.bot_choices()
        is_ob = onebot.target(self.umo)
        official = bool(self.grant and not is_ob and self.phase in ("busy", "bound"))
        save("state", dict(reply_ready=self.reply_ready,
            image_in=official and self.capabilities.get("image_in", False),
            wav_in=official and self.capabilities.get("wav_in", False),
            tts_out=official and self.capabilities.get("tts_out", False),
            media_out=official, media_sync=official and wire.transport_available(),
            text_sync=is_ob or wire.transport_available(),
            host=self.epoch,slot=self.slot,phase=self.phase,bots=bots,onebot_bots=ob,
            platform=onebot.PLATFORM if is_ob else "qq_official",
            grant_until=self.grant["until"] if self.grant else 0,
            binding=self.grant["id"] if self.grant else "", label=self.umo.split(":")[0],
            model_label=routing.label(self.route) if self.grant or self.code else "", media_v=int(not is_ob), media_mirror_v=int(not is_ob),
            reply_media=self.reply_media if self.answer else None, media_warning=self.media_warning if self.answer else "",
            code=self.code, last=self.rid, error=self.error, reply=self.answer,
            quoted=self.quoted if self.answer else False, notice=self.notice if self.answer else "",
            mirror_status=self.mirror_status, mirror_detail=self.mirror_detail,
            time=int(time.time()), until=int(self.deadline) if self.code else 0))
        self.last_write = time.monotonic()

    def valid(self):
        return (not self.dead and self.grant and not path("revoke").exists()
                and self.grant["start"] <= time.time() < self.grant["until"]
                and path("binding").is_file() and load("binding") == self.grant)

    def live(self):
        return (self.valid() and self.phase == "busy" and not self.failed
                and time.monotonic() < self.inflight)

    def cancel(self):
        for e in (self.pending, self.active):
            if e is not None:
                e.stop_event()
        self.failed = "STOPPED"

    def forget(self):
        self.cancel()
        self.route = self.reply_media = None
        self.capabilities = {}
        self.snapshot = Snapshot("state", "work")
        self.media_warning = ""
        self.grant = self.challenge = self.channel = None
        self.mirror_status = "off"
        self.mirror_detail = {}
        self.umo = self.code = self.answer = self.error = self.rid = self.notice = ""
        self.quoted = False
        self.slot = secrets.token_hex(16)
        self.phase = "unbound"
        self.drop()
        for name in ("binding", "request", "work", "state", "revoke"):
            path(name).unlink(missing_ok=True)

    def drop(self):
        self.reply_ready = False
        self.pending = self.active = self.req = self.final = self.out = self.text = None
        self.inflight = self.failed = None
        self.attachment = self.speech = self.input_key = self.media_permit = None

    async def terminate(self):
        global _owner
        self.dead = True
        if _owner is self:
            _owner = None
        self.cancel()
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        if self.lease and not self.lease.closed:
            try:
                await self.solo.close()
                path("state").unlink(missing_ok=True)
            finally:
                self.lease.close()

    def halt(self, event, reason):
        event.stop_event()
        if event is self.pending:
            self.failed = reason

    @contextmanager
    def gate(self, code):
        try:
            yield
        except Refused:
            raise
        except Exception:
            raise Refused(code) from None

    def policy(self):
        ctx = self.context
        with self.gate("POLICY_CONFIG"):
            local_id = ctx.astrbot_config_mgr.get_conf_info(SOURCE)["id"]
            target_id = ctx.astrbot_config_mgr.get_conf_info(self.umo)["id"]
            with self.gate("PROFILE_MISMATCH"):
                need(local_id and local_id == target_id)
            for origin in (SOURCE, self.umo):
                config = ctx.get_config(umo=origin)
                s = config["platform_settings"]
                with self.gate("LOCAL_NOT_ALLOWED" if origin == SOURCE else "TARGET_NOT_ALLOWED"):
                    need(access.permits(s, origin))
                with self.gate("RUNTIME"):
                    need(config["agent"].get("runtime","astrbot") == "astrbot"
                         and self.local.device not in config["admins_id"])
                for name in (NAME,LM):
                    with self.gate("PLUGIN_DISABLED" if name == NAME else "LM_DISABLED"):
                        allowed = config.get("plugin_set",["*"])
                        need(("*" in allowed or name in allowed) and name not in config.get("disabled_plugins",[]))
            with self.gate("WAKE_PREFIX"):
                need(not s.get("friend_message_needs_wake_prefix"))
            with self.gate("FALLBACK"):
                need(not config["agent"]["config"]["model"].get("fallback_provider_ids"))
        conflict = access.conflict(SOURCE, self.umo)
        if conflict:
            raise Refused(conflict)
        with self.gate("DEVICE_CONFLICT"):
            need(not any(p.meta().id == DEVICE for p in ctx.platform_manager.platform_insts))
        with self.gate("PROVIDER_TOOLS"):
            need(routing.safe_parameters(self.provider.provider_config))
        with self.gate("PROVIDER_CHANGED"):
            need(self.provider_id == self.provider.meta().id and self.route == routing.describe(self.provider)
                 and (not self.grant or (self.grant["provider"] == self.provider_id
                      and routing.matches(self.grant, self.route))))
        for kind, pos, code in ((EventType.AdapterMessageEvent,0,"HOOK_ADMISSION"),
                                (EventType.OnLLMRequestEvent,-1,"HOOK_REQUEST"),
                                (EventType.OnDecoratingResultEvent,-1,"HOOK_DECORATE")):
            with self.gate(code):
                handlers = star_handlers_registry.get_handlers_by_event_type(kind)
                need(handlers and handlers[pos].handler_module_path == __name__)

    def allow_meter(self, event):
        # Admit only after command matching, and only for this local turn.
        if self.options.get("allow_context_meter") is not True or not event._meter_selected:
            return
        for origin in (SOURCE, self.umo):
            cfg = self.context.get_config(umo=origin)
            enabled = cfg.get("plugin_set", ["*"])
            if (METER not in enabled and "*" not in enabled) or METER in cfg.get("disabled_plugins", []):
                return
        stars = [s for s in self.context.get_all_stars() if s.name == METER or s.root_dir_name == METER]
        if len(stars) != 1:
            return
        m = stars[0]
        if (m.name == m.root_dir_name == METER and m.plugin_id == "bascomahh/" + METER
                and m.activated and m.initialized and m.version in ("1.4.0", "v1.4.0")):
            event.meter = m.plugin_id
            event.plugins_name.append(METER)

    def text_only(self, event, *, independent=False):
        # The scheduler creates a non-persistable snapshot per event. Never edit
        # a profile or a nested settings dict inherited from another scope.
        with self.gate("TTS_SCOPE"):
            scope = current_message_config.get()
            umo = SOURCE if independent else self.umo
            active = self.solo.pending if independent else self.active
            need(current_message_event.get() is event and active is event
                 and scope and scope.active and scope.umo == umo
                 and scope.context.plugin_manager.context is self.context
                 and event.get_extra("action_type") != "live")
            cfg = self.context.get_config(umo=umo)
            need(type(cfg) is AstrBotConfigSnapshot and cfg is scope.config
                 and scope.context.astrbot_config is cfg
                 and all(cfg is not base for base in self.context.astrbot_config_mgr.confs.values()))
            tts = cfg["provider_tts_settings"]
            if tts["enable"]:
                cfg["provider_tts_settings"] = {**tts, "enable": False}
                need(not self.context.get_config(umo=umo)["provider_tts_settings"]["enable"])

    async def arm(self, binding):
        ctx = self.context
        is_ob = onebot.target(self.umo)
        self.channel = None
        with self.gate("ONEBOT_LINK" if is_ob else "QQ_ADAPTER"):
            self.qq, = (p for p in ctx.platform_manager.platform_insts if p.meta().id == self.umo.split(":")[0])
            if is_ob:
                need(onebot.adapter(self.qq))
            else:
                need(type(self.qq) is QQOfficialPlatformAdapter and self.qq.meta().name == "qq_official")
        with self.gate("CID"):
            self.cid = await ctx.conversations.get_curr_conversation_id(self.umo)
            need(self.cid)
        if is_ob:
            with self.gate("ONEBOT_LINK"):
                self.channel = onebot.Channel(self.qq, self.umo, self.cid)
        with self.gate("BINDING_SCOPE"):
            self.address = self.channel.address if self.channel else Address(
                self.cid,self.qq.meta().id,self.qq.appid,"qq_official",self.umo.split(":")[2],self.umo)
            self.scope = pairing._scope(self.address).decode()
            if binding:
                need(self.scope == binding["scope"] and self.address.platform == binding.get("platform", "qq_official"))
        with self.gate("LM_REGISTRATION"):
            self.lm, = (s for s in ctx.get_all_stars() if s.root_dir_name == LM)
            need(self.lm.activated and self.lm.initialized and self.lm.version.lstrip("v") == "2.18.1"
                 and self.lm.star_cls.initializer.is_initialized and self.lm.star_cls.event_handler)
        with self.gate("PROVIDER"):
            self.provider = await ctx.get_using_provider_async(self.umo)
            route = routing.describe(self.provider)
            if binding:
                with self.gate("PROVIDER_CHANGED"):
                    need(self.provider.meta().id == binding["provider"] and routing.matches(binding, route))
            self.route = route
            self.provider_id = self.provider.meta().id
        with self.gate("RUNTIME"):
            self.runtime = ctx.agent._runtimes["astrbot"]
        self.policy()
        with self.gate("PERSONA"):
            self.persona = await self.persona_check()
            if binding:
                need(list(self.persona) == binding["persona"])
        await self.probe_media()
        if self.channel:
            with self.gate("ONEBOT_LINK"):
                await self.channel.login()
                need(await ctx.conversations.get_curr_conversation_id(self.umo) == self.cid
                     and ctx.get_platform_inst(self.address.instance) is self.qq
                     and not self.dead and not path("revoke").exists() and (not binding or self.valid()))
                self.channel.current()
        with self.gate("SESSION_BUSY"):
            need(not active_event_registry._events.get(self.umo) and not self.runtime.active_turn(self.umo))

    async def verify_provider(self, event):
        with self.gate("PROVIDER_CHANGED"):
            need(not event.get_extra("selected_provider") and not event.get_extra("selected_model")
                 and await self.context.get_using_provider_async(self.umo) is self.provider)
        self.policy()

    async def persona_check(self):
        # Compare selected persona in memory. No history export or prompt logging.
        ids = []
        for name in (self.address.platform,"paired_local"):
            identity, prompt, _ = await self.context.persona_manager.resolve_selected_persona(
                umo=self.umo,platform_name=name)
            need(identity and prompt and prompt["name"] == identity)
            ids.append((identity, digest(prompt["prompt"].encode())))
        need(ids[0] == ids[1])
        return ids[0]

    def check(self, event):
        local = type(event) is LocalInput
        if local:
            need(self.live() and event is self.pending and self.active is event
                 and event.role == "member" and event.get_platform_id() == DEVICE
                 and event.get_platform_name() == "paired_local"
                 and event.get_sender_id() == self.local.device
                 and event.message_obj.raw_message is None and event.message_str == self.text)
        else:
            need(self.phase == "pairing" and self.challenge is event and self.code
                 and not self.dead and not path("revoke").exists()
                 and self.start <= time.time() < self.deadline and time.monotonic()<self.pair_limit
                 and event.role in ("member","admin") and event.message_str == self.code)
            if self.channel:
                with self.gate("ONEBOT_PROOF"):
                    self.channel.incoming(event, self.code, self.start)
            else:
                need(type(event) is QQOfficialMessageEvent and event.bot is self.qq.client
                     and event.get_sender_id() == self.address.user_openid)
        if self.channel:
            with self.gate("ONEBOT_LINK"):
                self.channel.current()
        need(event._execution_active and current_message_event.get() is event
             and event.unified_msg_origin == self.umo and event.event_kind == "message"
             and active_event_registry._events.get(self.umo) == {event}
             and event.is_private_chat() and not event.get_extra("_consumed_wake_prefix")
             and not event.get_extra("handlers_parsed_params")
             and self.context.conversations.session_conversations.get(self.umo) == self.cid
             and self.context.get_platform_inst(self.address.instance) is self.qq
             and (self.channel is not None or self.qq.appid == self.address.app_id) and self.lm.activated and self.lm.initialized)

    async def witness(self, event):
        if self.channel:
            with self.gate("ONEBOT_PROOF"):
                self.proof = await self.channel.prove(event, self.code, self.start, lambda: self.check(event),
                                                      self.seen, self.scope)
            return
        a = self.address
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = key.public_key()
        verifier = Verifier(public, key_pin(public))
        raw = event.message_obj.raw_message
        stamp = datetime.fromisoformat(raw.raw_data["timestamp"])
        need(stamp.tzinfo and int(self.start) <= stamp.timestamp() <= time.time()
             and raw.content == event.message_str and not raw.attachments and not raw.mentions
             and not raw.raw_data.get("message_reference") and not raw.msg_elements
             and int(raw.message_type or 0) == 0 and raw.id not in self.seen)
        self.seen.add(raw.id)
        generation = time.monotonic_ns()
        nonce = secrets.token_hex(16).encode()
        def current():
            self.check(event)
            return g, generation, "local-owner-approved", self.qq.appid, raw.author.user_openid, "selected-c2c-user", True
        g = scoped.Grant(context=self.context, conversations=self.context.conversations,adapter=self.qq,
            client=self.qq.client,event=event,event_role=event.role,raw=raw,platform=a.platform,
            instance=a.instance,app_id=a.app_id,user_openid=a.user_openid,umo=a.umo,cid=a.cid,
            message_id=raw.id,generation=generation,expires=min(self.pair_limit,time.monotonic()+30),
            nonce=nonce,current=current)
        need(g._spent.acquire(False))
        frame, _ = await asyncio.wait_for(pairing._issue(g,b"GD2 "+nonce,pairing._sha(a.umo),
                        self.scope.encode(),lambda data: pairing.sign(key,data),time.monotonic()+2),2)
        with self.gate("SIGNATURE"):
            verifier.verify(frame,nonce,a)
        self.proof = digest(frame)

    async def confirm(self, event):
        if (self.phase != "pairing" or self.challenge is not None or event.message_str != self.code
                or event.unified_msg_origin != self.umo):
            return
        self.challenge = event
        try:
            self.check(event)
            self.policy()
            await self.verify_provider(event)
            await self.witness(event)
            need(self.persona == await self.persona_check())
            await self.verify_provider(event)
            self.check(event)
            now = int(time.time())
            grant = dict(umo=self.umo, scope=self.scope, platform=self.address.platform, id=secrets.token_hex(16),
                         start=now,until=now+30*86400,provider=self.provider.meta().id,route=self.route,
                         device=self.local.device,persona=list(self.persona),proof=self.proof)
            need(not path("binding").exists())
            save("binding",grant)
            self.grant = grant
            self.phase, self.code = "bound", ""
            self.slot = secrets.token_hex(16)
            self.snapshot.publish(self)
        except Exception as ex:
            if self.challenge is event and not self.dead:
                self.forget()
                self.error = str(ex) if isinstance(ex,Refused) else "PAIR_PROOF"
                self.snapshot.publish(self)
        finally:
            if self.challenge is event:
                self.challenge = None

    @filter.custom_filter(Exact, False, priority=sys.maxsize)
    async def first(self, event: AstrMessageEvent):
        if type(event) is IndependentInput:
            self.solo.admit(event)
            return
        if type(event) in (QQOfficialMessageEvent, onebot.AiocqhttpMessageEvent):
            event.stop_event()
            await self.confirm(event)
            return
        try:
            need(event is self.pending and self.active is None and self.live()
                 and not self.runtime.active_turn(self.umo))
            self.active = event
            self.check(event)
            self.policy()
            keys = [(h.handler_module_path,h.handler_name) for h in event.get_extra("activated_handlers")]
            need(keys and keys[0] == (__name__,"first")
                 and set(keys[1:]) <= {("astrbot.builtin_stars.astrbot.main","handle_empty_mention")})
            need(event.is_at_or_wake_command and {NAME,LM} <= set(event.plugins_name))
            self.text_only(event)
            event.set_extra("enable_streaming",False)
            event.set_extra("enable_reasoning",False)
            need(self.persona == await self.persona_check())
            self.check(event)
            event.should_call_llm(False)
        except Exception as ex:
            self.halt(event, str(ex) if isinstance(ex, Refused) else "ADMISSION")

    def concerns(self,event):
        return type(event) is LocalInput

    @filter.on_waiting_llm_request(priority=1000000)
    async def waiting(self, event: AstrMessageEvent):
        if type(event) is IndependentInput:
            try:
                self.solo.check(event)
                need(not event.waited and not event.get_extra("provider_request"))
                event.waited = True
            except Exception:
                event.reject("SOLO_POLICY")
            return
        if not self.concerns(event):
            return
        try:
            self.check(event)
            need(not self.waited and not event.get_extra("provider_request"))
            await self.verify_provider(event)
            self.waited = True
        except Exception as ex:
            self.halt(event, str(ex) if isinstance(ex, Refused) else "waiting")

    @filter.on_llm_request(priority=-1000000)
    async def lock(self, event: AstrMessageEvent, req):
        if type(event) is IndependentInput:
            await self.solo.before_request(event, req)
            return
        if not self.concerns(event):
            return
        try:
            req.func_tool = None
            self.check(event)
            self.policy()
            need(self.waited and not self.req and not req.tool_calls_result and req.prompt == event.message_str
                 and not req.image_urls and not req.audio_urls and req.conversation
                 and (req.conversation.user_id,req.conversation.cid) == (self.umo,self.cid))
            await self.verify_provider(event)
            self.check(event)
            with self.gate("PROVIDER_CHANGED"):
                need(not req.model or req.model == self.route["model"])
                req.model = self.route["model"]
            if self.attachment:
                with self.gate("MEDIA_UNSUPPORTED"):
                    need(routing.accepts(self.provider, self.attachment.type.removesuffix("_url")))
            self.req = req
            # agent_input.refresh_* reselects the profile after admission. Permit
            # the observer only after tools and the final conversation are checked.
            self.allow_meter(event)
        except Exception as ex:
            self.halt(event, str(ex) if isinstance(ex, Refused) else "request")

    @filter.on_agent_begin(priority=-1000000)
    async def attach(self, event: AstrMessageEvent, run_context):
        # Only the validated in-memory part for this explicit turn. No local path,
        # automatic caption service, URL resolution or global STT stage.
        if not self.concerns(event) or self.attachment is None:
            return
        try:
            self.check(event)
            need(self.req and not self.req.func_tool and not event.get_extra("attached_once")
                 and run_context.context.event is event and self.req.model == self.route["model"])
            self.policy()
            message = run_context.messages[-1]
            parts = message.content
            if isinstance(parts, str):
                parts = [TextPart(text=parts)]
            need(message.role == "user" and parts and all(type(p) is TextPart for p in parts)
                 and parts[0].text == self.text)
            message.content = [*parts, self.attachment]
            event.set_extra("attached_once", True)
        except Exception:
            self.halt(event, "MEDIA_INVALID")
            # The stock runner catches ordinary hook exceptions and continues.
            # Cancel this one model execution rather than generating text without its attachment.
            raise asyncio.CancelledError()

    def reply_parts(self, chain):
        if all(type(part) is Plain for part in chain.chain):
            return plain(chain), None, None
        with self.gate("MEDIA_REPLY"):
            # Preserve verified plain text, even if the renderer cannot open this
            # kind of media. Never resolve a file/URL or turn it into a text POST.
            kinds = (Image, Record, Video, File)
            indexes = [i for i,p in enumerate(chain.chain) if type(p) is not Plain]
            need(all(type(chain.chain[i]) in kinds for i in indexes))
            picture = None
            if not self.channel and len(indexes) == 1 and type(chain.chain[indexes[0]]) is Image:
                try:
                    picture = media.inline_image(chain.chain[indexes[0]])
                except ValueError:
                    pass
            text = "".join(p.text for p in chain.chain if type(p) is Plain)
            text = text or ("[图片]" if picture else "[暂不支持的媒体]")
            need(text.strip() and len(text.encode()) < 12000)
            return text, picture, tuple((i,type(chain.chain[i])) for i in indexes)

    @filter.on_agent_done(priority=-1000000)
    async def done(self, event: AstrMessageEvent, run_context, response):
        if type(event) is IndependentInput:
            try:
                self.solo.check(event)
                need(event.waited and not event.completed and run_context.run_end_reason == "completed"
                     and not run_context.run_error and response and not response.tools_call_name)
                event.completed = True
            except Exception:
                event.reject("SOLO_POLICY")
            return
        if not self.concerns(event):
            return
        try:
            self.check(event)
            need(self.req and not self.req.func_tool and not self.req.tool_calls_result
                 and not self.final and run_context.run_end_reason=="completed"
                 and not run_context.run_error and response and not response.tools_call_name)
            with self.gate("REPLY_TYPE"):
                need(self.attachment is None or event.get_extra("attached_once"))
                self.final, self.reply_media, self.picture_pos = self.reply_parts(response.result_chain)
                if self.picture_pos and not self.reply_media:
                    self.media_warning = "UNSUPPORTED_REPLY"
        except Exception as ex:
            self.halt(event,str(ex) if isinstance(ex, Refused) else "completion")

    @filter.on_decorating_result(priority=-1000000)
    async def before_send(self, event: AstrMessageEvent):
        if type(event) is IndependentInput:
            try:
                self.solo.check(event)
                self.text_only(event, independent=True)
                result = event.get_result()
                if result is not None:
                    result.use_t2i(False)
                    need(result.use_t2i_ is False)
            except Exception:
                event.clear_result()
                event.reject("SOLO_POLICY")
            return
        if not self.concerns(event):
            return
        try:
            self.check(event)
            self.text_only(event)
            result = event.get_result()
            need(self.req and self.req.func_tool is None and not self.req.tool_calls_result
                 and not self.out and event.delivery is None and result.is_llm_result())
            # The stock runner snapshots and rebuilds the output before decoration.
            # Match the independent copies before extracting the media for the GUI.
            need(self.reply_parts(result) == (self.final, self.reply_media, self.picture_pos))
            if self.picture_pos:
                result.chain[:] = [p for p in result.chain if type(p) is Plain] or [Plain(self.final)]
            result.use_t2i(False)
            need(result.use_t2i_ is False)
            settings = self.context.get_config(umo=self.umo)["platform_settings"]
            event.delivery = TextDelivery(event, result, self.final, settings)
        except Exception:
            event.clear_result()
            self.halt(event,"REPLY_TYPE")

    @filter.after_message_sent(priority=1000000)
    async def delivered(self, event: AstrMessageEvent):
        if not self.concerns(event):
            return
        try:
            self.check(event)
            need(not self.out and event.delivery is not None)
            self.out = event.delivery.finish(event)
            event.notice_task = asyncio.current_task()
        except Exception:
            self.halt(event,"REPLY_PARTS")

    @filter.after_message_sent(priority=-1000000)
    async def after(self, event: AstrMessageEvent):
        if not self.concerns(event):
            return
        try:
            self.check(event)
            need(event.notice_task is asyncio.current_task())
            event.delivery.expected(event)
            event.notice_task = None
            need(self.complete(event))
        except Exception:
            self.halt(event,"REPLY_PARTS")

    def complete(self, event):
        d = event.delivery
        return (d is not None and d.sealed and d.complete() and event.notice_task is None
                and d.raw == self.final and d.text == self.out and not self.failed)


    def settle(self, error="", reply="", uncertain=False):
        if uncertain:
            self.cancel()
        self.drop()
        self.error,self.answer=error,reply
        if not reply:
            self.quoted, self.notice = False, ""
            self.reply_media, self.media_warning = None, ""
        self.answer_until=time.monotonic()+60
        self.phase="unknown" if uncertain else ("bound" if self.grant else "unbound")
        if not self.grant:
            self.channel = None
            self.umo=self.code=""
        if self.mirror_status == "pending":
            self.mirror_status = "skipped"
        self.snapshot.publish(self, release=not uncertain)

    async def command(self):
        """One-use slot. Claim before dispatch. A leftover work file is never resubmitted."""
        req=load("request")
        if req.get("host") != self.epoch or req.get("slot") != self.slot:
            path("request").unlink()
            return
        if self.phase=="unknown":
            if req.get("op")!="ack" or not self.valid() or req.get("binding")!=self.grant["id"]:
                path("request").unlink()
                return
            path("work").unlink(missing_ok=True)
        path("request").rename(path("work"))
        self.slot=secrets.token_hex(16)
        self.rid=req["rid"]
        self.error=self.answer=""
        self.reply_media, self.media_warning = None, ""
        self.mirror_status="off"
        self.mirror_detail={}
        try:
            with self.gate("STALE"):
                need(re.fullmatch("[0-9a-f]{32}",self.rid) and abs(time.time()-req["time"])<12)
            if self.solo.task is not None and req["op"] in ("bind", "send"):
                raise Refused("SESSION_BUSY")
            if req["op"]=="bind":
                with self.gate("TARGET"):
                    need(self.phase=="unbound" and not self.grant and not path("binding").exists())
                    self.umo=req["text"]
                    need(TARGET.fullmatch(self.umo) or onebot.target(self.umo))
                self.phase = "busy"  # Match the new RID only as in progress during admission.
                await self.arm(None)
                need(not path("revoke").exists())
                self.code="GD配对-"+secrets.token_hex(6).upper()
                self.start=time.time()
                self.deadline=self.start+120
                self.pair_limit=time.monotonic()+120
                self.phase="pairing"
                self.snapshot.publish(self, release=True)
                return
            with self.gate("BINDING_SCOPE"):
                need(self.valid() and req["binding"]==self.grant["id"])
            if req["op"]=="ack":
                need(self.phase=="unknown")
                self.settle()
                return
            need(req["op"]=="send" and self.phase=="bound")
            self.phase = "busy"
            await self.arm(self.grant)
            text=req["text"]
            with self.gate("TEXT_ONLY"):
                prefixes=self.context.get_config(umo=self.umo)["wake_prefix"]
                need(text.strip()==text and 0<len(text.encode("utf-16-le"))<=4000
                     and all(ch.isprintable() or ch in "\t\n" or ord(ch)>=0xa0 for ch in text)
                     and not text.startswith(("/","!","／","GD配对-"))
                     and not any(prefix and text.startswith(prefix) for prefix in prefixes))
            need(self.valid())
            await self.prepare_media(req)
            need(self.valid())
            self.text=text
            if req.get("mirror") is True:
                self.mirror_status="pending"
            self.policy()
            self.inflight=time.monotonic()+150
            self.waited=False
            self.pending=self.local.message(self)
            if not self.snapshot.publish(self):
                self.settle("IPC_WRITE")
                return
            need(self.live())
            self.local.commit_event(self.pending)
        except Exception as exc:
            error=str(exc) if isinstance(exc,Refused) else "REFUSED"
            self.settle(error,uncertain=self.pending is not None)

    async def prepare_media(self, req):
        self.attachment = self.speech = self.input_key = self.media_permit = None
        if self.channel:
            with self.gate("ONEBOT_TEXT_ONLY"):
                need("media" not in req and "speak" not in req and not req.get("mirror_media"))
            return
        # Earlier clients consented to text only. A live per-turn permit plus
        # this explicit extension are both required for any upload.
        if req.get("mirror") is True and req.get("mirror_media") is True:
            self.media_permit = self.rid
        if "media" not in req and "speak" not in req:
            return
        with self.gate("MEDIA_INVALID"):
            need((req.get("mirror") is False or self.media_permit)
                 and ("speak" not in req or req["speak"] is True))
            if "media" in req:
                content = media.validated(req["media"])
                with self.gate("MEDIA_UNSUPPORTED"):
                    need(routing.accepts(self.provider, content["kind"]))
                    handlers = star_handlers_registry.get_handlers_by_event_type(EventType.OnAgentBeginEvent)
                    need(handlers and handlers[-1].handler_module_path == __name__)
                self.input_key = media.fingerprint(content)
                self.attachment = media.content_part(content)
        if req.get("speak"):
            try:
                self.speech = await self.speech_provider()
            except Exception:
                self.media_warning = "SPEECH_UNAVAILABLE"

    async def speech_provider(self):
        need(self.context.get_config(umo=self.umo)["provider_tts_settings"]["enable"])
        provider = await self.context.get_using_tts_provider_async(self.umo)
        need(media.wav_provider(provider))
        return provider

    async def read_aloud(self, e):
        if self.speech is None or self.media_warning:
            return
        try:
            async with asyncio.timeout(24):
                need(self.reply_media is None
                     and await self.speech_provider() is self.speech)
                need(self.live() and self.pending is e and self.complete(e)
                     and not active_event_registry._events.get(self.umo)
                     and self.context.conversations.session_conversations.get(self.umo) == self.cid)
                start = time.time()
                result = await self.speech.get_audio(self.out)
                need(await self.speech_provider() is self.speech and self.live() and self.pending is e)
                self.reply_media = media.speech_file(result, start)
        except Exception:
            self.media_warning = "SPEECH_UNAVAILABLE"

    async def mirror_reply(self, event):
        # Consume opt-in before any await. The on-disk work slot also prevents
        # replay if this process exits before the local reply is committed.
        if self.mirror_status != "pending":
            return
        payload = dict(self.reply_media) if self.reply_media else None
        if self.attachment or self.speech or payload or self.media_warning:
            self.mirror_status = "media_local"
            if self.media_warning or not self.media_permit or self.media_permit != self.rid or not payload:
                return
            try:
                if media.fingerprint(payload) == self.input_key:
                    return
            except Exception:
                return
        else:
            self.mirror_status = "skipped"
        detail = self.mirror_detail = {"stage": "binding"}
        rid, address, grant, answer = self.rid, self.address, self.grant, self.out

        def allowed():
            if not (self.live() and self.rid == rid and self.grant is grant
                    and self.pending is event is self.active and not event._execution_active
                    and type(event) is LocalInput and event.role == "member"
                    and event.get_platform_name() == "paired_local"
                    and event.get_sender_id() == grant["device"]
                    and answer == self.out and self.complete(event)
                    and self.reply_media == payload and not self.media_warning
                    and (not payload or self.media_permit == rid)
                    and event.unified_msg_origin == self.umo == grant["umo"] == address.umo
                    and self.cid == address.cid == self.context.conversations.session_conversations.get(self.umo)
                    and pairing._scope(address).decode() == grant["scope"]
                    and self.context.get_platform_inst(address.instance) is self.qq
                    and not active_event_registry._events.get(self.umo)
                    and not self.runtime.active_turn(self.umo)
                    and self.lm.activated and self.lm.initialized):
                return False
            self.policy()
            if self.channel:
                self.channel.current()
            return wire.permitted(rid)

        async def recheck():
            if not allowed() or await self.context.get_using_provider_async(self.umo) is not self.provider:
                return False
            if await self.context.conversations.get_curr_conversation_id(self.umo) != address.cid:
                return False
            return self.persona == await self.persona_check() and allowed()

        try:
            if not await recheck():
                return
        except Exception:
            return
        if self.channel:
            self.mirror_status = await self.channel.mirror(answer, allowed)
            return
        if payload is None:
            try:
                async with asyncio.timeout(12):
                    self.mirror_status = await wire.send_once(self.qq, address, answer, check=allowed,
                                                              detail=detail, recheck=recheck)
            except Exception:
                self.mirror_status = detail.get("message", "skipped")
            return

        caption = "" if self.final == "[图片]" else answer
        try:
            async with asyncio.timeout(18):
                self.mirror_status = await wire.send_media_once(self.qq, address, caption, payload,
                                        check=allowed, detail=detail, recheck=recheck)
        except Exception:
            if detail.get("message"):
                self.mirror_status = "media_unknown"
            elif detail.get("upload") == "ok":
                self.mirror_status = "upload_stopped"
            else:
                self.mirror_status = "upload_unknown"

    async def check_turn(self):
        e=self.pending
        if not self.live():
            self.settle(self.failed or "UNKNOWN",uncertain=True)
        elif (self.active is None and e is not None and e.is_stopped()
              and not e._execution_active and not self.waited and not self.req):
            self.settle("HOST_STOPPED")
        elif self.active is e and not e._execution_active:
            if (self.out and self.req and self.complete(e)
                and self.context.conversations.session_conversations.get(self.umo)==self.cid
                and not active_event_registry._events.get(self.umo)
                and self.persona == await self.persona_check() and self.live()):
                self.reply_ready = True
                self.snapshot.publish(self)
                await self.read_aloud(e)
                await self.mirror_reply(e)
                if self.valid() and self.context.conversations.session_conversations.get(self.umo)==self.cid:
                    self.quoted, self.notice = e.delivery.quoted, e.notice
                    self.settle(reply=self.out)
                else:
                    self.settle("UNKNOWN",uncertain=True)
            else:
                self.settle("REPLY_PARTS" if e.delivery and not self.out else "UNKNOWN",uncertain=True)

    async def observe(self, operation):
        # A long persona/SDK/TTS await must not starve either mailbox. Only this
        # watchdog claims requests; while waiting it never dispatches another.
        job = asyncio.create_task(operation)
        try:
            async with asyncio.timeout(55):
                while not job.done():
                    await asyncio.wait({job}, timeout=.4)
                    if job.done():
                        break
                    if self.dead or path("revoke").exists():
                        self.cancel()
                        return
                    if time.monotonic() - self.last_write > 2:
                        self.snapshot.publish(self)
                    if time.monotonic() - self.solo.last_write > 2:
                        self.solo.snapshot.publish(self.solo)
                if job.cancelled():
                    raise Refused("FINAL_CHECK")
                job.result()
        finally:
            if not job.done():
                job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    async def step(self):
        if path("revoke").exists():
            self.forget()
            self.snapshot.publish(self)
            return
        if self.grant and self.phase == "bound" and not self.valid():
            self.settle("EXPIRED", uncertain=True)
            return
        if self.answer and time.monotonic() > self.answer_until:
            self.reply_media, self.media_warning = None, ""
            self.answer = self.notice = ""
            self.quoted = False
            if self.snapshot.dirty:
                self.phase, self.error = "unknown", "INTERRUPTED"
            self.snapshot.publish(self)
        if self.phase == "busy":
            await self.observe(self.check_turn())
        elif self.phase == "pairing" and (time.time() >= self.deadline or time.monotonic() >= self.pair_limit):
            self.challenge = None
            self.phase, self.code, self.error = "unknown", "", "PAIR_EXPIRED"
            self.snapshot.publish(self)
        elif self.snapshot.dirty:
            self.snapshot.publish(self)
        elif self.phase != "pairing" and path("request").exists():
            await self.observe(self.command())
        if time.monotonic() - self.last_write > 2:
            self.snapshot.publish(self)

    async def watch(self):
        while not self.dead:
            self.solo.tick()
            try:
                await self.step()
            except Exception:
                # Never retry a claimed command. Leave the work marker for an
                # explicit acknowledgement or revocation if execution is unclear.
                if self.phase != "unknown":
                    self.slot = secrets.token_hex(16)
                    code = "FINAL_CHECK" if self.phase == "busy" else "IPC_READ"
                    self.settle(code, uncertain=bool(self.grant))
                else:
                    self.snapshot.publish(self)
            await asyncio.sleep(.15 if self.phase == "busy" else .38)
