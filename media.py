"""Bounded inline media. No URL resolution or access to client-supplied paths."""
import base64
import io
import hashlib
import os
from pathlib import Path
import stat
import struct
import tempfile
import time
import wave

from PIL import Image

LIMIT = 1 << 20


def _check(ok):
    if not ok:
        raise ValueError("Invalid media")


def _png_size(raw):
    # Reject before Pillow reads chunks. The decoder still verifies the file.
    _check(33 <= len(raw) <= LIMIT and raw[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
    size = struct.unpack_from(">II", raw, 16)
    _check(min(size) > 0 and max(size) <= 4096)
    return size


def _png(raw, out):
    size = _png_size(raw)
    _check(raw.endswith(b"\0\0\0\0IEND\xaeB\x60\x82"))
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as pic:
        _check(pic.size == size and pic.n_frames == 1 and not pic.is_animated)
        pic.verify()
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as pic:
        _check(pic.size == size)
        mode = "RGBA" if "A" in pic.getbands() or "transparency" in pic.info else "RGB"
        clean = pic.convert(mode)
        clean.info.clear()
        clean.save(out, format="PNG")


def _wav(raw, out):
    _check(raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
           and int.from_bytes(raw[4:8], "little") == len(raw) - 8)
    with wave.open(io.BytesIO(raw), "rb") as audio:
        rate = audio.getframerate()
        _check(audio.getnchannels() == 1 and audio.getsampwidth() == 2
               and audio.getcomptype() == "NONE" and 8000 <= rate <= 48000)
        # wave rounds non-byte-aligned sample widths and ignores a trailing half sample.
        pos, chunks = 12, []
        while pos < len(raw):
            tag, size = struct.unpack_from("<4sI", raw, pos)
            pos += 8
            if tag == b"fmt ":
                _check(size >= 16 and struct.unpack_from("<HHIIHH", raw, pos)
                       == (1, 1, rate, rate * 2, 2, 16))
                chunks.append(tag)
            elif tag == b"data":
                _check(size == audio.getnframes() * 2 > 0)
                chunks.append(tag)
            pos += size + (size & 1)
        _check(pos == len(raw) and chunks == [b"fmt ", b"data"])
        frames = audio.readframes(audio.getnframes())
        _check(len(frames) == audio.getnframes() * 2)
    with wave.open(out, "wb") as clean:
        clean.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        clean.writeframes(frames)


def validated(obj):
    """Return a metadata-free canonical PNG or mono PCM16 WAV."""
    try:
        _check(type(obj) is dict and set(obj) == {"kind", "data"})
        kind, data = obj["kind"], obj["data"]
        _check(type(kind) is str and kind in ("image", "audio"))
        _check(type(data) is str and 0 < len(data) <= 4 * ((LIMIT + 2) // 3))
        raw = base64.b64decode(data, validate=True)
        _check(0 < len(raw) <= LIMIT and base64.b64encode(raw).decode("ascii") == data)
        out = io.BytesIO()
        (_png if kind == "image" else _wav)(raw, out)
        _check(0 < out.tell() <= LIMIT)
        return {"kind": kind, "data": base64.b64encode(out.getvalue()).decode("ascii")}
    except Exception:
        raise ValueError("Invalid media") from None


def fingerprint(content):
    """Compare canonical local/response media in this turn only. Never persist the digest."""
    raw = base64.b64decode(content["data"], validate=True)
    if content["kind"] == "audio":
        # Both sides passed through _wav: canonical PCM16 with no arbitrary chunks.
        return "audio", hashlib.sha256(raw).digest()
    _check(content["kind"] == "image")
    size = _png_size(raw)
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as pic:
        _check(pic.size == size)
        digest = hashlib.sha256()
        for top in range(0, pic.height, 128):
            strip = pic.crop((0, top, pic.width, min(top + 128, pic.height)))
            digest.update(strip.convert("RGBA").tobytes())
        return "image", pic.size, digest.digest()


def content_part(obj):
    """For validated input only. Temporary excludes restored context, not raw events."""
    from astrbot.core.agent.message import AudioURLPart, ImageURLPart

    if obj["kind"] == "image":
        url = "data:image/png;base64," + obj["data"]
        return ImageURLPart(image_url=ImageURLPart.ImageURL(url=url)).mark_as_temp()
    _check(obj["kind"] == "audio")
    url = "data:audio/wav;base64," + obj["data"]
    return AudioURLPart(audio_url=AudioURLPart.AudioURL(url=url)).mark_as_temp()


def inline_image(component):
    from astrbot.api.message_components import Image as ComponentImage

    _check(type(component) is ComponentImage and not component.url and not component.path
           and type(component.file) is str and component.file.startswith("base64://"))
    return validated({"kind": "image", "data": component.file[9:]})


def speech_file(path, started):
    """Read only a fresh host TTS result. Its lifecycle remains with the host."""
    from astrbot.core.utils.astrbot_path import get_astrbot_system_tmp_path, get_astrbot_temp_path

    try:
        p = Path(path)
        _check(p.is_absolute() and p.suffix.lower() == ".wav" and ".." not in p.parts
               and not p.drive.startswith("\\\\") and ":" not in str(p)[len(p.drive):])
        root = Path(get_astrbot_temp_path())
        if not p.is_relative_to(root):
            root = Path(get_astrbot_system_tmp_path())
            _check(root.parent == Path(tempfile.gettempdir())
                   and root.name in (".astrbot", ".astrbot-tmp") and p.is_relative_to(root))
        _check(root.is_absolute() and root != Path(tempfile.gettempdir()))
        for entry in (*reversed(p.parents), p):
            info = entry.lstat()
            _check(not stat.S_ISLNK(info.st_mode)
                   and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        now = time.time()
        _check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= LIMIT
               and now - 300 <= started <= info.st_mtime <= now
               and getattr(info, "st_birthtime", info.st_mtime) >= started
               and p.resolve(strict=True) == p)
        with p.open("rb") as stream:
            _check(os.path.samestat(info, os.fstat(stream.fileno())))
            raw = stream.read(LIMIT + 1)
            _check(len(raw) == info.st_size and os.fstat(stream.fileno()).st_mtime_ns == info.st_mtime_ns)
        return validated({"kind": "audio", "data": base64.b64encode(raw).decode("ascii")})
    except Exception:
        raise ValueError("Invalid speech file") from None


# Stock 4.30.5 adapters with local WAV output paths. This is a *candidate*
# contract, not an assertion about the service's response codec/size.
_WAV_SOURCES = {
    "azure_tts_source": ("AzureNativeProvider", "AzureTTSProvider"),
    "dashscope_tts": ("ProviderDashscopeTTSAPI",),
    "deepseek_tts_api_source": ("ProviderDeepSeekTTSAPI",),
    "edge_tts_source": ("ProviderEdgeTTS",),
    "gemini_tts_source": ("ProviderGeminiTTSAPI",),
    "genie_tts": ("GenieTTSProvider",),
    "gsvi_tts_source": ("ProviderGSVITTS",),
    "minimax_tts_api_source": ("ProviderMiniMaxTTSAPI",),
    "openai_tts_api_source": ("ProviderOpenAITTSAPI",),
    "stepfun_tts_api_source": ("ProviderStepFunTTSAPI",),
}


def wav_provider(provider):
    cls = type(provider)
    family = cls.__module__.removeprefix("astrbot.core.provider.sources.")
    return (cls.__module__.startswith("astrbot.core.provider.sources.")
            and cls.__name__ in _WAV_SOURCES.get(family, ()))
