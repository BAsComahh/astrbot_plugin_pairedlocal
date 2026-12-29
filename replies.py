"""Validate AstrBot 4.30.5's native decorated sends, not just the last send."""
from astrbot.api.message_components import Plain, Reply

from .box import need


def local_body(parts, message_id, quoted):
    if quoted:
        need(parts and type(parts[0]) is Reply and parts[0] == Reply(id=message_id))
        parts = parts[1:]
    need(parts and all(type(p) is Plain and p.text.strip() for p in parts))
    return parts


class TextDelivery:
    """One model response. The framework derives sends from the same Plain objects."""

    def __init__(self, event, result, raw, settings):
        self.result = result
        self.raw = raw
        self.prefix = settings["reply_prefix"] or ""
        self.segmented = bool(settings["segmented_reply"]["enable"])
        self.quoted = bool(settings["reply_with_quote"])
        self.anchor = event.message_obj.message_id
        self.parts = None
        self.sent = []
        self.sealed = False

    def expected(self, event):
        need(event.get_result() is self.result and self.result.is_llm_result()
             and self.anchor == event.message_obj.message_id)
        # RespondStage extracts the quote before segmented sends, not before a whole send.
        parts = local_body(self.result.chain, self.anchor, self.quoted and not self.segmented)
        if self.parts is None:
            values = tuple(p.text for p in parts)
            raw = self.prefix + self.raw
            if self.segmented:
                # The stock splitter strips whitespace and can drop terminal punctuation.
                # Never reconstruct filtered content or accept injected/reordered text.
                pos = 0
                for text in values:
                    start = raw.find(text, pos)
                    need(start >= pos and not raw[pos:start].strip(" \t\n\r。.!！?？…~"))
                    pos = start + len(text)
                need(not raw[pos:].strip(" \t\n\r。.!！?？…~"))
            else:
                need("".join(values) == raw)
            self.parts = tuple(parts)
            self.values = values
            self.text = ("\n" if self.segmented else "").join(values)
            need(len(self.text.encode()) < 12000)
        need(len(parts) == len(self.parts) and all(p is original and p.text == value
             for p, original, value in zip(parts, self.parts, self.values)))
        return self.parts

    def check_send(self, event, message):
        need(not self.sealed)
        expected = self.expected(event)
        n = len(self.sent)
        body = local_body(message.chain, self.anchor, self.quoted and n == 0)
        if self.segmented:
            need(n < len(expected) and len(body) == 1 and body[0] is expected[n])
        else:
            need(n == 0 and len(body) == len(expected) and all(a is b for a, b in zip(body, expected)))
        return "".join(p.text for p in body)

    def finish(self, event):
        self.expected(event)
        need(not self.sealed and self.complete())
        self.sealed = True
        return self.text

    def complete(self):
        return self.parts is not None and self.sent == (list(self.values) if self.segmented else [self.text])
