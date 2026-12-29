"""Limit the bound route to native adapters whose ordinary message contract was checked."""
import math
import re

from astrbot.core.provider.sources.gemini_source import ProviderGoogleGenAI
from astrbot.core.provider.sources.openai_source import ProviderOpenAIOfficial
from .box import digest, need

GOOGLE = "googlegenai_chat_completion"
CHAT = "openai_chat_completion"
LEGACY = "gemini-3.8-flash"


def safe_parameters(cfg):
    if any(cfg.get(k) for k in ("gm_native_coderunner", "gm_native_search", "gm_url_context", "xai_native_search")):
        return False
    extra = cfg.get("custom_extra_body")
    if extra is None:
        return True
    if not isinstance(extra, dict):
        return False
    for key, value in extra.items():
        if key == "reasoning_effort":
            if value not in ("none", "minimal", "low", "medium", "high", "xhigh"):
                return False
        elif key not in ("temperature", "top_p", "top_k", "max_tokens", "max_completion_tokens",
                          "presence_penalty", "frequency_penalty", "seed") or type(value) not in (int, float) or not math.isfinite(value):
            return False
    return True


def describe(provider):
    cfg = provider.provider_config
    model = provider.get_model()
    need(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}", model)
         and model.lower() != "unknown" and not any(s in model.lower() for s in
           ("realtime", "search", "computer-use", "deep-research", "live-", "native-audio")))
    if type(provider) is ProviderGoogleGenAI:
        need(cfg["type"] == GOOGLE and model.startswith("gemini-"))
        endpoint = provider.api_base or ""
    else:
        need(type(provider) is ProviderOpenAIOfficial and cfg["type"] == CHAT and "api_version" not in cfg)
        endpoint = str(provider.client.base_url)
    return dict(kind=cfg["type"], model=model, endpoint=digest(endpoint.encode()))


def matches(grant, route):
    if "route" not in grant:
        return route["kind"] == GOOGLE and route["model"] == LEGACY
    return grant["route"] == route


def label(route):
    if not route:
        return ""
    return ("Gemini" if route["kind"] == GOOGLE else "Chat Completions") + " · " + route["model"]


def accepts(provider, kind):
    # OpenAI 4.30.5 may silently strip unsupported media on retry. Text only there.
    modes = provider.provider_config.get("modalities")
    return type(provider) is ProviderGoogleGenAI and isinstance(modes, list) and kind in modes
